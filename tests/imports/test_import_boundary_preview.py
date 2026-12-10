"""Offline tests for exact batch-boundary expansion and the protected preview."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from tests.admin.test_admin_auth import DIGEST, TOKEN, admin_auth, request
from import_boundary_preview import ROUTE, SOURCE, parse_selection, summarize_batches


class ImportBoundaryPreviewTests(unittest.TestCase):
    def test_interval_math(self):
        self.assertEqual(summarize_batches([(2, 10), (8, 15), (20, 30)], 5, 25),
                         (3, [(2, 15), (20, 30)], [(2, 4), (26, 30)], [(16, 19)]))
        self.assertEqual(summarize_batches([(2, 10), (11, 20)], 2, 20),
                         (2, [(2, 20)], [], []))
        self.assertEqual(summarize_batches([], 5, 25), (0, [], [], [(5, 25)]))
        self.assertEqual(summarize_batches([(4294967295, 4294967295)], 4294967295, 4294967295),
                         (1, [(4294967295, 4294967295)], [], []))
        self.assertEqual(summarize_batches([(10, 20)], 5, 25),
                         (1, [(10, 20)], [], [(5, 9), (21, 25)]))

    def test_invalid_paths(self):
        for suffix in ("/2026-02-30/2/3", "/2025-06-18/1/3", "/2025-06-18/3/2",
                       "/2025-06-18/2/4294967296", "/2025-06-18/2/3/extra"):
            with self.assertRaises(ValueError):
                parse_selection(ROUTE + suffix)

    def test_authenticated_preview_is_scan_and_reset_specific(self):
        with tempfile.TemporaryDirectory() as folder:
            database = Path(folder) / "inventory.sqlite"
            with sqlite3.connect(database) as connection:
                connection.executescript("""
                    CREATE TABLE source_scans (id INTEGER, source TEXT, observed_at TEXT);
                    CREATE TABLE source_objects (source TEXT, reset_date TEXT, last_seen_scan INTEGER,
                        compression TEXT, first_ledger INTEGER, last_ledger INTEGER);
                """)
                connection.executemany("INSERT INTO source_scans VALUES (?, ?, ?)", [
                    (1, SOURCE, "old"), (2, SOURCE, "current"), (3, "other", "other scan")
                ])
                connection.executemany("INSERT INTO source_objects VALUES (?, ?, ?, ?, ?, ?)", [
                    (SOURCE, "2025-06-18", 2, "zstd", 2, 10),
                    (SOURCE, "2025-06-18", 2, "zstd", 20, 30),
                    (SOURCE, "2025-06-18", 1, "zstd", 11, 19),
                    (SOURCE, "2024-12-18", 2, "zstd", 11, 19),
                    ("other", "2025-06-18", 2, "zstd", 11, 19),
                    (SOURCE, "2025-06-18", 2, "zstd", 40, 50),
                ])
            before = database.read_bytes()
            app = admin_auth.create_app({
                admin_auth.DIGEST_ENV: DIGEST, admin_auth.ACCOUNTS_ENV: "administrator",
                admin_auth.AUDIT_ENV: Path(folder) / "audit.sqlite",
                "TESTNET_ARCHIVE_SOURCE_INVENTORY_DATABASE": database,
            })
            path = ROUTE + "/2025-06-18/5/25"
            response = request(app, PATH_INFO=path, HTTP_AUTHORIZATION="Bearer " + TOKEN)
            self.assertEqual(response["status"], "200 OK")
            body = response["body"].decode()
            self.assertIn("requested ledgers: 5–25", body)
            self.assertIn("2 matching compressed batch(es)", body)
            self.assertIn("<dd>2–10, 20–30</dd>", body)
            self.assertIn("<dd>2–4, 26–30</dd>", body)
            self.assertIn("<dd>11–19</dd>", body)
            self.assertIn("No import has started", body)
            self.assertEqual(database.read_bytes(), before)
            self.assertEqual(request(app, PATH_INFO=path)["status"], "401 Unauthorized")
