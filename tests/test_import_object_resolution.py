"""Exercise automatic source resolution through the authorized WSGI route."""

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode
from unittest.mock import patch

from test_admin_auth import DIGEST, TOKEN, admin_auth, request
from import_object_resolution import RESOLVE_ROUTE, SOURCE


def interval(reset, first, last):
    return {"reset_date": reset, "first_ledger": first, "last_ledger": last}


class ImportObjectResolutionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "inventory.sqlite"
        self.reset, self.other = "2025-06-18", "2025-12-18"
        self.settings = {admin_auth.DIGEST_ENV: DIGEST, admin_auth.ACCOUNTS_ENV: "administrator",
                         admin_auth.AUDIT_ENV: Path(self.temp.name) / "audit.sqlite3",
                         "TESTNET_ARCHIVE_SOURCE_INVENTORY_DATABASE": str(self.db)}
        with sqlite3.connect(self.db) as c:
            c.executescript("""
                CREATE TABLE source_scans (id INTEGER PRIMARY KEY, source TEXT);
                CREATE TABLE source_objects (source TEXT, reset_date TEXT, object_key TEXT,
                    first_ledger INTEGER, last_ledger INTEGER, size_bytes INTEGER, last_seen_scan INTEGER);
            """)
            c.executemany("INSERT INTO source_scans VALUES (?, ?)", [(1, SOURCE), (2, SOURCE), (3, "other")])
            for reset, label, first, last, scan in [
                (self.reset, "a", 2, 10, 2), (self.reset, "b", 8, 15, 2),
                (self.reset, "c", 20, 30, 2), (self.reset, "stale", 16, 19, 1),
                (self.other, "a", 2, 30, 2),
            ]:
                key = "v1.1/stellar/ledgers/testnet/" + reset + "/" + label
                c.execute("INSERT INTO source_objects VALUES (?, ?, ?, ?, ?, ?, ?)",
                          (SOURCE, reset, key, first, last, 100, scan))

    def page(self, ranges=None, **overrides):
        query = urlencode({"ranges": json.dumps(ranges if ranges is not None else [
            interval(self.reset, 5, 25)])})
        return request(admin_auth.create_app(self.settings), **{
            "PATH_INFO": RESOLVE_ROUTE, "HTTP_AUTHORIZATION": "Bearer " + TOKEN,
            "QUERY_STRING": query, **overrides})

    def test_intersections_gaps_deduplication_and_reset_isolation(self):
        before = self.db.read_bytes()
        response = self.page([interval(self.reset, 5, 9), interval(self.reset, 12, 25),
                              interval(self.reset, 8, 10), interval(self.other, 2, 2)])
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(response["headers"]["Cache-Control"], "no-store")
        plan = json.loads(response["body"])
        self.assertEqual(plan["scan_id"], 2)
        self.assertEqual([o["object_key"].rsplit("/", 1)[1] for o in plan["objects"]], ["a", "b", "c", "a"])
        self.assertEqual(plan["missing_ranges"], [interval(self.reset, 16, 19)])
        self.assertEqual(plan["ranges"], [interval(self.reset, 5, 10), interval(self.reset, 12, 25),
                                         interval(self.other, 2, 2)])
        self.assertEqual(self.db.read_bytes(), before)

    def test_exact_boundaries_and_unlisted_reset(self):
        plan = json.loads(self.page([interval(self.reset, 10, 10),
                                    interval("2024-01-01", 2, 4294967295)])["body"])
        self.assertEqual(len(plan["objects"]), 2)
        self.assertEqual(plan["missing_ranges"], [interval("2024-01-01", 2, 4294967295)])

    def test_validation_auth_and_no_partial_plan(self):
        for ranges in ([], [interval(self.reset, True, 10)], [interval(self.reset, 10, 2)],
                       [interval("2025-02-30", 2, 10)], [interval(self.reset, 2, 4294967296)]):
            self.assertEqual(self.page(ranges)["status"], "400 Bad Request")
        self.assertEqual(self.page(QUERY_STRING="ranges=[]&token=bad")["status"], "400 Bad Request")
        self.assertEqual(self.page(HTTP_AUTHORIZATION="")["status"], "401 Unauthorized")
        self.assertEqual(self.page(REQUEST_METHOD="POST", QUERY_STRING="")["status"], "405 Method Not Allowed")
        with patch("import_object_resolution.MAX_OBJECTS", 1):
            result = self.page()
            self.assertEqual(result["status"], "413 Payload Too Large")
            self.assertNotIn("objects", json.loads(result["body"]))
        self.settings[admin_auth.ACCOUNTS_ENV] = "other"
        self.assertEqual(self.page()["status"], "403 Forbidden")

    def test_unavailable_and_empty_scan_distinct(self):
        with sqlite3.connect(self.db) as c:
            c.execute("DELETE FROM source_objects")
        self.assertEqual(json.loads(self.page()["body"])["missing_ranges"], [interval(self.reset, 5, 25)])
        with sqlite3.connect(self.db) as c:
            c.execute("DELETE FROM source_scans")
        self.assertEqual(self.page()["status"], "503 Service Unavailable")
        self.db.unlink()
        result = self.page()
        self.assertEqual(result["status"], "503 Service Unavailable")
        self.assertNotIn(str(self.db).encode(), result["body"])
        self.assertFalse(self.db.exists())
