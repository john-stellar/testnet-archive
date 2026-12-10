"""UTC selection uses observed close times, exact identities, and protected GET."""

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from tests.admin.test_admin_auth import DIGEST, TOKEN, admin_auth, request
from import_time_range import KEY_PREFIX, SOURCE, SCHEMA, TIME_ROUTE, catalog_rows, parse_range


class ImportTimeRangeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.db, self.metadata = root / "inventory.sqlite", root / "times.json"
        self.settings = {admin_auth.DIGEST_ENV: DIGEST, admin_auth.ACCOUNTS_ENV: "administrator",
                         admin_auth.AUDIT_ENV: root / "audit.sqlite3",
                         "TESTNET_ARCHIVE_SOURCE_INVENTORY_DATABASE": str(self.db),
                         "TESTNET_ARCHIVE_IMPORT_TIMESTAMPS": str(self.metadata)}
        self.query = "start=1970-01-01T00%3A03%3A20&end=1970-01-01T00%3A05%3A00"
        self.key = KEY_PREFIX + "2025-06-18/FFFFFFFD--2-10.xdr.zst"
        self.other = KEY_PREFIX + "2025-08-14/FFFFFFFD--2-10.xdr.zst"
        with sqlite3.connect(self.db) as c:
            c.executescript("""
                CREATE TABLE source_scans (id INTEGER PRIMARY KEY, source TEXT);
                CREATE TABLE source_objects (source TEXT, reset_date TEXT, object_key TEXT,
                   first_ledger INTEGER, last_ledger INTEGER, size_bytes INTEGER, last_seen_scan INTEGER);
            """)
            c.executemany("INSERT INTO source_scans VALUES (?, ?)", [(1, SOURCE), (2, SOURCE)])
            c.executemany("INSERT INTO source_objects VALUES (?, ?, ?, ?, ?, ?, ?)", [
                (SOURCE, "2025-06-18", self.key, 2, 10, 100, 2),
                (SOURCE, "2025-08-14", self.other, 2, 10, 100, 2),
                (SOURCE, "2025-06-18", "unknown", 11, 20, 100, 2),
                (SOURCE, "2025-06-18", "stale", 21, 30, 100, 1),
            ])
        self.rows = [
            {"reset_date": "2025-06-18", "object_key": self.key,
             "first_ledger": 2, "last_ledger": 10, "size_bytes": 100,
             "first_close_time": 100, "last_close_time": 200},
            {"reset_date": "2025-08-14", "object_key": self.other,
             "first_ledger": 2, "last_ledger": 10, "size_bytes": 100,
             "first_close_time": 301, "last_close_time": 400},
        ]
        self.save()

    def save(self):
        self.metadata.write_text(json.dumps({"schema": SCHEMA, "objects": self.rows}))

    def page(self, **overrides):
        return request(admin_auth.create_app(self.settings), **{
            "HTTP_AUTHORIZATION": "Bearer " + TOKEN, "PATH_INFO": TIME_ROUTE,
            "QUERY_STRING": self.query, **overrides})

    def test_overlap_is_inclusive_and_reset_qualified(self):
        before = self.db.read_bytes()
        response = self.page()
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(response["headers"]["Cache-Control"], "no-store")
        body = response["body"].decode()
        self.assertIn(self.key, body)
        self.assertNotIn(self.other, body)
        self.assertIn("1 matching candidate object(s); 1 object(s) excluded", body)
        self.assertEqual(before, self.db.read_bytes())
        self.rows[0]["size_bytes"] = 99
        self.save()
        self.assertIn(b"0 matching candidate object(s); 2 object(s) excluded", self.page()["body"])

    def test_range_validation_and_protection(self):
        self.assertEqual(parse_range(self.query)[:2], (200, 300))
        self.assertEqual(self.page(HTTP_AUTHORIZATION="")["status"], "401 Unauthorized")
        self.assertEqual(self.page(REQUEST_METHOD="POST", QUERY_STRING="")["status"], "405 Method Not Allowed")
        for query in ("start=bad&end=bad", self.query + "&token=abc",
                      "start=2025-02-30T00:00&end=2025-03-01T00:00",
                      "start=2025-03-02T00:00&end=2025-03-01T00:00",
                      "start=2025-03-01T00:00%2B01:00&end=2025-03-01T00:00"):
            self.assertEqual(self.page(QUERY_STRING=query)["status"], "400 Bad Request")
        self.assertEqual(self.page(PATH_INFO="/admin/whoami")["status"], "400 Bad Request")
        self.settings[admin_auth.ACCOUNTS_ENV] = "other"
        self.assertEqual(self.page()["status"], "403 Forbidden")

    def test_missing_and_invalid_metadata_are_not_empty_results(self):
        self.metadata.unlink()
        response = self.page()
        self.assertEqual(response["status"], "503 Service Unavailable")
        self.assertNotIn(str(self.metadata).encode(), response["body"])
        self.rows[0]["first_close_time"] = None
        self.save()
        self.assertEqual(self.page()["status"], "503 Service Unavailable")
        self.settings.pop("TESTNET_ARCHIVE_IMPORT_TIMESTAMPS")
        self.assertIn(b"not configured", self.page()["body"])

    def test_export_uses_close_bounds_and_refuses_failed_audit(self):
        report = {"failed": 0, "results": [{
            "source_uri": "s3://aws-public-blockchain/" + self.key,
            "reset_date": "2025-06-18", "ledger_range": {"first": 2, "last": 10},
            "size_bytes": 100, "first_close_time": 100, "last_close_time": 200,
        }]}
        self.assertEqual(catalog_rows(report)["objects"], self.rows[:1])
        report["failed"] = 1
        with self.assertRaises(ValueError):
            catalog_rows(report)
