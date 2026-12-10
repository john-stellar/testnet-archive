"""Exercise the administrator import dashboard through the WSGI boundary."""

import base64
import hashlib
import json
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

from tests.admin.test_admin_auth import DIGEST, TOKEN, admin_auth, request
from admin_imports import SOURCE
from testnet_archive import BUCKET, PREFIX


class AdminImportsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "inventory.sqlite"
        self.auth = {"HTTP_AUTHORIZATION": "Bearer " + TOKEN}
        self.settings = {admin_auth.DIGEST_ENV: DIGEST,
                         admin_auth.ACCOUNTS_ENV: "administrator",
                         admin_auth.AUDIT_ENV: Path(self.temp.name) / "audit.sqlite3"}

    def page(self, **overrides):
        app = admin_auth.create_app(self.settings)
        return request(app, **{**self.auth, "PATH_INFO": "/admin/imports", **overrides})

    def populate(self, *, empty=False):
        with sqlite3.connect(self.database) as connection:
            connection.executescript("""
                CREATE TABLE source_scans (id INTEGER PRIMARY KEY, source TEXT, observed_at TEXT);
                CREATE TABLE source_objects (source TEXT, reset_date TEXT, size_bytes INTEGER,
                    first_ledger INTEGER, last_ledger INTEGER, last_seen_scan INTEGER);
            """)
            connection.executemany("INSERT INTO source_scans VALUES (?, ?, ?)", [
                (1, SOURCE, "old"), (2, SOURCE, "2026-01-01T00:00:00Z"),
                (3, "other", "other source"),
            ])
            if not empty:
                connection.executemany("INSERT INTO source_objects VALUES (?, ?, ?, ?, ?, ?)", [
                    (SOURCE, "2025-06-18", 1000, 2, 10, 2),
                    (SOURCE, "2025-06-18", 2000, 20, 30, 2),
                    (SOURCE, "<script>", 10, 2, 2, 2),
                    (SOURCE, "2024-01-01", 5, 2, 2, 1),
                    ("other", "2020-01-01", 5, 2, 2, 3),
                ])
        self.settings["TESTNET_ARCHIVE_SOURCE_INVENTORY_DATABASE"] = str(self.database)

    def test_authentication_and_read_only_route(self):
        self.assertEqual(self.page(HTTP_AUTHORIZATION="")["status"], "401 Unauthorized")
        self.assertEqual(self.page(**{"wsgi.url_scheme": "http"})["status"], "403 Forbidden")
        self.assertEqual(self.page(REQUEST_METHOD="POST")["status"], "405 Method Not Allowed")
        self.assertEqual(self.page(QUERY_STRING="reset=2025-06-18")["status"], "400 Bad Request")
        self.assertEqual(self.page(PATH_INFO="/admin/imports/extra")["status"], "404 Not Found")
        response = self.page()
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(response["headers"]["Content-Type"], "text/html; charset=utf-8")
        self.assertEqual(response["headers"]["Cache-Control"], "no-store")
        self.assertIn("frame-ancestors 'none'", response["headers"]["Content-Security-Policy"])
        self.assertIn(b"<h1>Import dashboard</h1>", response["body"])
        self.assertIn(b"not configured", response["body"])
        self.assertNotIn(TOKEN.encode(), response["body"])
        self.assertNotIn(DIGEST.encode(), response["body"])

    def test_authenticated_but_unlisted_principal_is_denied(self):
        self.settings[admin_auth.ACCOUNTS_ENV] = "other-account"
        self.assertEqual(self.page()["status"], "403 Forbidden")

    def test_latest_scan_summary_is_reset_qualified_and_escaped(self):
        self.assertEqual(SOURCE, BUCKET + "/" + PREFIX)
        self.populate()
        before = self.database.read_bytes()
        response = self.page()
        body = response["body"].decode()
        self.assertEqual(response["status"], "200 OK")
        self.assertIn("2026-01-01T00:00:00Z", body)
        self.assertIn('<th scope="row">2025-06-18</th><td>2</td><td>3,000</td><td>2 – 30</td>', body)
        self.assertIn("&lt;script&gt;", body)
        self.assertNotIn("<script>", body)
        self.assertNotIn("2024-01-01", body)
        self.assertNotIn("2020-01-01", body)
        self.assertIn("not imported", body)
        self.assertEqual(self.database.read_bytes(), before)

    def test_missing_database_does_not_create_file_or_leak_path(self):
        self.settings["TESTNET_ARCHIVE_SOURCE_INVENTORY_DATABASE"] = str(self.database)
        response = self.page()
        self.assertEqual(response["status"], "503 Service Unavailable")
        self.assertFalse(self.database.exists())
        self.assertNotIn(str(self.database).encode(), response["body"])

    def test_empty_scan_and_no_scan_are_distinct(self):
        self.populate(empty=True)
        self.assertIn(b"No source objects were listed", self.page()["body"])
        with sqlite3.connect(self.database) as connection:
            connection.execute("DELETE FROM source_scans")
        self.assertIn(b"No completed source inventory scan", self.page()["body"])

    def test_selection_range_status_uses_same_scan_and_imported_snapshot(self):
        self.populate()
        snapshot = Path(self.temp.name) / "coverage.json"
        snapshot.write_text(json.dumps({
            "schema": "stellar-testnet-archive-coverage-v1",
            "resets": [
                {"reset_date": "2025-06-18", "ranges": [[5, 8], [12, 15], [28, 35]]},
                {"reset_date": "2024-01-01", "ranges": [[2, 100]]},
            ],
        }), encoding="utf-8")
        self.settings["TESTNET_ARCHIVE_IMPORTED_COVERAGE_SNAPSHOT"] = str(snapshot)
        before = self.database.read_bytes(), snapshot.read_bytes()
        response = self.page()
        body = response["body"].decode()
        self.assertEqual(response["status"], "200 OK")
        self.assertIn('class="range-imported">5–8, 12–15, 28–30</td>', body)
        self.assertIn('class="range-available">2–4, 9–10, 20–27</td>', body)
        self.assertIn('class="range-unavailable">11, 16–19</td>', body)
        self.assertNotIn("2024-01-01", body)
        self.assertNotIn(str(snapshot), body)
        self.assertIn("not a guarantee", body)
        style = re.search(r"<style>(.*?)</style>", body, re.S)[1]
        digest = base64.b64encode(hashlib.sha256(style.encode()).digest()).decode()
        csp = response["headers"]["Content-Security-Policy"]
        self.assertIn("style-src 'sha256-" + digest + "'", csp)
        self.assertNotIn("unsafe-inline", csp)
        self.assertEqual((self.database.read_bytes(), snapshot.read_bytes()), before)
        self.assertNotIn(b"range-imported", self.page(HTTP_AUTHORIZATION="")["body"])

    def test_missing_or_invalid_imported_snapshot_is_not_empty_coverage(self):
        self.populate()
        snapshot = Path(self.temp.name) / "coverage.json"
        self.settings["TESTNET_ARCHIVE_IMPORTED_COVERAGE_SNAPSHOT"] = str(snapshot)
        for data in (None, '{"schema":"wrong"}'):
            if data is not None:
                snapshot.write_text(data, encoding="utf-8")
            body = self.page()["body"].decode()
            self.assertIn("Imported coverage is unknown", body)
            self.assertIn("Listed upstream (import status unknown)", body)
            self.assertIn("Unlisted upstream (import status unknown)", body)
            self.assertIn('class="range-unknown">Unknown</td>', body)
            self.assertNotIn('class="range-available">', body)
            self.assertNotIn('class="range-unavailable">', body)
        snapshot.write_text('{"schema":"stellar-testnet-archive-coverage-v1","resets":[]}',
                            encoding="utf-8")
        body = self.page()["body"].decode()
        self.assertIn('class="range-imported">None</td>', body)
        self.assertIn('class="range-available">2–10, 20–30</td>', body)
        self.assertIn('class="range-unavailable">11–19</td>', body)
