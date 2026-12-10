"""Exercise automatic source resolution through the authorized WSGI route."""

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode
from unittest.mock import patch

from tests.admin.test_admin_auth import DIGEST, TOKEN, admin_auth, request
from import_object_resolution import (
    RESOLVE_ROUTE, SOURCE, recurring_storage_cost, ImportLimits,
    OBJECT_LIMIT_ENV, BYTE_LIMIT_ENV, RECORD_LIMIT_ENV,
)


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
        costs = plan["recurring_storage_cost"]
        self.assertEqual(costs["compressed_bytes"], 400)
        self.assertEqual(costs["object_count"], 4)
        self.assertEqual(plan["ranges"], [interval(self.reset, 5, 10), interval(self.reset, 12, 25),
                                         interval(self.other, 2, 2)])
        self.assertEqual(self.db.read_bytes(), before)

    def test_destination_retention_excludes_exact_objects_only(self):
        from import_time_range import SCHEMA
        path = Path(self.temp.name) / "retained.json"
        self.settings["TESTNET_ARCHIVE_RETAINED_OBJECT_CATALOG"] = str(path)
        def retained(reset, key, first, last, size):
            return {**interval(reset, first, last),
                    "object_key": "v1.1/stellar/ledgers/testnet/" + reset + "/" + key,
                    "size_bytes": size, "first_close_time": 1, "last_close_time": 2}
        rows = [retained(self.reset, "a", 2, 10, 100),
                retained(self.reset, "b", 8, 15, 99),
                retained(self.other, "c", 20, 30, 100)]
        path.write_text(json.dumps({"schema": SCHEMA, "objects": rows}))
        plan = json.loads(self.page()["body"])
        self.assertEqual(len(plan["objects"]), 3)
        self.assertEqual(plan["missing_ranges"], [interval(self.reset, 16, 19)])
        self.assertEqual(plan["recurring_storage_cost"]["compressed_bytes"], 300)
        self.assertEqual(plan["incremental_storage"]["retained_object_count"], 1)
        self.assertEqual(plan["incremental_storage"]["incremental_compressed_bytes"], 200)
        self.assertEqual(plan["incremental_recurring_storage_cost"]["compressed_bytes"], 200)
        rows = [retained(self.reset, "a", 2, 10, 100),
                retained(self.reset, "b", 8, 15, 100),
                retained(self.reset, "c", 20, 30, 100)]
        path.write_text(json.dumps({"schema": SCHEMA, "objects": rows}))
        plan = json.loads(self.page()["body"])
        self.assertEqual(plan["incremental_storage"]["incremental_object_count"], 0)
        self.assertEqual(plan["import_size_limits"]["compressed_bytes"], 300)
        self.settings[BYTE_LIMIT_ENV] = "299"
        self.assertEqual(self.page()["status"], "413 Payload Too Large")
        del self.settings[BYTE_LIMIT_ENV]
        self.assertTrue(all(row["monthly_usd"] == "0.000000" for row in
                            plan["incremental_recurring_storage_cost"]["scenarios"]))
        path.write_text(json.dumps({"schema": SCHEMA, "objects": []}))
        self.assertEqual(json.loads(self.page()["body"])["incremental_storage"]
                         ["incremental_compressed_bytes"], 300)
        path.write_text("{}")
        self.assertEqual(self.page()["status"], "503 Service Unavailable")
        path.unlink()
        self.assertEqual(self.page()["status"], "503 Service Unavailable")
        del self.settings["TESTNET_ARCHIVE_RETAINED_OBJECT_CATALOG"]
        unknown = json.loads(self.page()["body"])["incremental_storage"]
        self.assertEqual(unknown["retention_status"], "unknown")
        self.assertEqual(unknown["incremental_compressed_bytes"], 300)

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
        plan = json.loads(self.page()["body"])
        self.assertEqual(plan["missing_ranges"], [interval(self.reset, 5, 25)])
        self.assertEqual(plan["recurring_storage_cost"]["compressed_bytes"], 0)
        self.assertTrue(all(row["monthly_usd"] == "0.000000" for row in
                            plan["recurring_storage_cost"]["scenarios"]))
        with sqlite3.connect(self.db) as c:
            c.execute("DELETE FROM source_scans")
        self.assertEqual(self.page()["status"], "503 Service Unavailable")
        self.db.unlink()
        result = self.page()
        self.assertEqual(result["status"], "503 Service Unavailable")
        self.assertNotIn(str(self.db).encode(), result["body"])
        self.assertFalse(self.db.exists())


    def test_configurable_limits_count_full_deduplicated_batches(self):
        before = self.db.read_bytes()
        ranges = [interval(self.reset, 2, 2), interval(self.reset, 4, 4),
                  interval(self.reset, 12, 12), interval(self.other, 2, 2)]
        self.settings.update({OBJECT_LIMIT_ENV: "3", BYTE_LIMIT_ENV: "300",
                              RECORD_LIMIT_ENV: "46"})
        response = self.page(ranges)
        self.assertEqual(response["status"], "200 OK")
        sizes = json.loads(response["body"])["import_size_limits"]
        self.assertEqual((sizes["object_count"], sizes["compressed_bytes"],
                          sizes["ledger_records"]), (3, 300, 46))
        self.assertEqual((sizes["max_objects"], sizes["max_compressed_bytes"],
                          sizes["max_ledger_records"]), (3, 300, 46))
        for name, limit, message in (
            (OBJECT_LIMIT_ENV, "2", "source objects"),
            (BYTE_LIMIT_ENV, "299", "compressed bytes"),
            (RECORD_LIMIT_ENV, "45", "whole-batch ledger records"),
        ):
            previous = self.settings[name]
            self.settings[name] = limit
            rejected = self.page(ranges)
            self.assertEqual(rejected["status"], "413 Payload Too Large")
            payload = json.loads(rejected["body"])
            self.assertEqual(set(payload), {"error"})
            self.assertIn(message, payload["error"])
            self.settings[name] = previous
        self.assertEqual(self.db.read_bytes(), before)

    def test_single_ledger_charged_entire_batch_and_empty_plan(self):
        self.settings.update({BYTE_LIMIT_ENV: "99", RECORD_LIMIT_ENV: "9"})
        self.assertEqual(self.page([interval(self.reset, 2, 2)])["status"],
                         "413 Payload Too Large")
        self.settings[BYTE_LIMIT_ENV] = "100"
        self.settings[RECORD_LIMIT_ENV] = "8"
        self.assertEqual(self.page([interval(self.reset, 2, 2)])["status"],
                         "413 Payload Too Large")
        self.settings[RECORD_LIMIT_ENV] = "9"
        self.assertEqual(self.page([interval(self.reset, 2, 2)])["status"], "200 OK")
        plan = json.loads(self.page([interval(self.reset, 16, 19)])["body"])
        self.assertEqual(plan["import_size_limits"]["compressed_bytes"], 0)
        self.assertEqual(plan["import_size_limits"]["ledger_records"], 0)
        self.assertEqual(plan["missing_ranges"], [interval(self.reset, 16, 19)])

    def test_invalid_server_limits_fail_at_startup(self):
        for name in (OBJECT_LIMIT_ENV, BYTE_LIMIT_ENV, RECORD_LIMIT_ENV):
            for invalid in ("0", "-1", "1.5", "", " 1", "1e3", "9" * 20, True):
                with self.subTest(name=name, invalid=invalid), self.assertRaises(ValueError):
                    admin_auth.create_app({**self.settings, name: invalid})
        with self.assertRaises(ValueError):
            ImportLimits.from_settings({OBJECT_LIMIT_ENV: "2001"})
        with self.assertRaises(ValueError):
            ImportLimits.from_settings({BYTE_LIMIT_ENV: str(2**63)})
        with self.assertRaises(ValueError):
            ImportLimits.from_settings({RECORD_LIMIT_ENV: str(2**63)})
        self.assertEqual(ImportLimits.from_settings({}),
                         ImportLimits(2000, 100 * 2**30, 2_000_000))

    def test_client_cannot_override_limits(self):
        self.settings[BYTE_LIMIT_ENV] = "99"
        query = urlencode({"ranges": json.dumps([interval(self.reset, 2, 2)]),
                           "max_compressed_bytes": "100"})
        self.assertEqual(self.page(QUERY_STRING=query)["status"], "400 Bad Request")
        self.assertEqual(self.page(HTTP_AUTHORIZATION="")["status"], "401 Unauthorized")


class RecurringStorageCostTests(unittest.TestCase):
    def test_decimal_units_and_annual_cost(self):
        result = recurring_storage_cost([{"size_bytes": 10**12}])
        rows = {row["provider"]: row for row in result["scenarios"]}
        self.assertEqual(result["currency"], "USD")
        self.assertEqual(result["rates_as_of"], "2026-12-05")
        self.assertEqual(rows["Backblaze B2"]["monthly_usd"], "6.950000")
        self.assertEqual(rows["Backblaze B2"]["annual_usd"], "83.400000")
        self.assertEqual(rows["Cloudflare R2 Standard"]["monthly_usd"], "15.000000")
        self.assertEqual(rows["Cloudflare R2 Infrequent Access"]["annual_usd"], "120.000000")
        self.assertEqual(rows["AWS S3 Glacier Deep Archive"]["billing_unit_bytes"], 2**30)
        self.assertEqual(rows["AWS S3 Glacier Deep Archive"]["monthly_usd"], "0.922009")
        self.assertEqual(rows["Google Cloud Storage Archive (Iowa)"]["monthly_usd"], "1.117587")

    def test_binary_units_and_subcent_annual_cost(self):
        result = recurring_storage_cost([{"size_bytes": 2**30}])
        rows = {row["provider"]: row for row in result["scenarios"]}
        self.assertEqual(rows["AWS S3 Glacier Deep Archive"]["monthly_usd"], "0.000990")
        self.assertEqual(rows["AWS S3 Glacier Deep Archive"]["annual_usd"], "0.011880")
        self.assertEqual(rows["Google Cloud Storage Archive (Iowa)"]["annual_usd"], "0.014400")
        tiny = recurring_storage_cost([{"size_bytes": 1000}])["scenarios"][1]
        self.assertEqual(tiny["monthly_usd"], "0.000000")
        self.assertEqual(tiny["annual_usd"], "0.000000")
