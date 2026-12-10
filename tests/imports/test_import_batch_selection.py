"""Read-only batch selection pages and their authenticated routing."""
import json
import sqlite3
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

from tests.admin.test_admin_auth import DIGEST, TOKEN, admin_auth, request
from import_batch_selection import SOURCE, ROUTE, PAGE_SIZE

PREFIX = "v1.1/stellar/ledgers/testnet/"


class Checkboxes(HTMLParser):
    def __init__(self):
        super().__init__()
        self.batches = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "input" and "data-batch" in values:
            self.batches.append(json.loads(values["data-batch"]))


class BatchSelectionTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "inventory.sqlite"
        self.settings = {admin_auth.DIGEST_ENV: DIGEST, admin_auth.ACCOUNTS_ENV: "administrator",
                         admin_auth.AUDIT_ENV: Path(folder.name) / "audit.sqlite3",
                         "TESTNET_ARCHIVE_SOURCE_INVENTORY_DATABASE": str(self.db)}
        self.auth = {"HTTP_AUTHORIZATION": "Bearer " + TOKEN}
        with sqlite3.connect(self.db) as conn:
            conn.executescript("""
                CREATE TABLE source_scans (id INTEGER PRIMARY KEY, source TEXT, observed_at TEXT);
                CREATE TABLE source_objects (source TEXT, reset_date TEXT, object_key TEXT,
                    relative_key TEXT, first_ledger INTEGER, last_ledger INTEGER, size_bytes INTEGER,
                    compression TEXT, last_seen_scan INTEGER);
            """)
            conn.executemany("INSERT INTO source_scans VALUES (?, ?, ?)",
                             [(1, SOURCE, "old"), (2, SOURCE, "latest"), (3, "other", "other")])
            def row(reset, ledger, scan=2, source=SOURCE, compression="zstd"):
                key = f"{0xffffffff - ledger:08X}--{ledger}.xdr.zst"
                return (source, reset, PREFIX + reset + "/" + key, key,
                        ledger, ledger, ledger * 10, compression, scan)
            conn.executemany("INSERT INTO source_objects VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             [row("2025-06-18", i) for i in range(2, 2 + PAGE_SIZE + 1)] +
                             [row("2025-09-01", 2), row("2024-01-01", 2, 1),
                              row("2024-01-02", 2, 3, "other"),
                              row("2025-06-18", 999, compression="other")])

    def page(self, path=ROUTE, **overrides):
        return request(admin_auth.create_app(self.settings),
                       **{**self.auth, "PATH_INFO": path, **overrides})

    def parse(self, response):
        parser = Checkboxes()
        parser.feed(response["body"].decode())
        return parser.batches

    def test_reset_list_and_bounded_exact_batch_pages(self):
        before = self.db.read_bytes()
        dashboard = self.page("/admin/imports")
        self.assertIn(ROUTE.encode(), dashboard["body"])
        index = self.page()
        self.assertEqual(index["status"], "200 OK")
        self.assertIn(b"/2/2025-06-18/0", index["body"])
        self.assertNotIn(b"2024-01-01", index["body"])
        self.assertNotIn(b"2024-01-02", index["body"])
        first = self.page(ROUTE + "/2/2025-06-18/0")
        self.assertEqual(first["status"], "200 OK")
        self.assertIn(b"Next batches", first["body"])
        batches = self.parse(first)
        self.assertEqual(len(batches), PAGE_SIZE)
        self.assertEqual(batches[0], {"reset_date": "2025-06-18",
                         "object_key": PREFIX + "2025-06-18/FFFFFFFD--2.xdr.zst",
                         "relative_key": "FFFFFFFD--2.xdr.zst"})
        next_page = self.page(ROUTE + f"/2/2025-06-18/{PAGE_SIZE}")
        self.assertEqual(len(self.parse(next_page)), 1)
        self.assertIn(b"Previous batches", next_page["body"])
        self.assertNotIn(b"Next batches", next_page["body"])
        other = self.parse(self.page(ROUTE + "/2/2025-09-01/0"))[0]
        self.assertEqual(other["relative_key"], batches[0]["relative_key"])
        self.assertNotEqual(other["object_key"], batches[0]["object_key"])
        self.assertEqual(self.db.read_bytes(), before)
        self.assertIn("script-src 'sha256-", first["headers"]["Content-Security-Policy"])
        self.assertEqual(first["headers"]["Cache-Control"], "no-store")

    def test_auth_method_invalid_and_stale_page(self):
        self.assertEqual(self.page(HTTP_AUTHORIZATION="")["status"], "401 Unauthorized")
        self.assertEqual(self.page(REQUEST_METHOD="POST")["status"], "405 Method Not Allowed")
        self.assertEqual(self.page(ROUTE + "/2/2025-06-18/1")["status"], "400 Bad Request")
        self.assertEqual(self.page(ROUTE + "/2/2025-13-01/0")["status"], "400 Bad Request")
        self.assertEqual(self.page(ROUTE + "/2/2024-01-01/0")["status"], "404 Not Found")
        with sqlite3.connect(self.db) as conn:
            conn.execute("INSERT INTO source_scans VALUES (4, ?, 'new')", (SOURCE,))
        self.assertEqual(self.page(ROUTE + "/2/2025-06-18/0")["status"], "409 Conflict")
        self.assertEqual(self.parse(self.page()), [])
        self.settings[admin_auth.ACCOUNTS_ENV] = "other"
        self.assertEqual(self.page()["status"], "403 Forbidden")
