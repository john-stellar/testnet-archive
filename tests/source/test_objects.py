"""Persistent discovery records, reset identity, and transaction rollback."""
import importlib.util
import io
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from tests.test_inventory import RESET, OLDER, batch, listing

spec = importlib.util.spec_from_file_location(
    "persist_source_objects", Path(__file__).resolve().parents[2] / "tools" / "persist-source-objects.py"
)
catalog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(catalog)


class SourceObjectsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.database = Path(folder.name) / "source-objects.sqlite3"

    def scan(self, *pages):
        responses = iter(pages)
        result = catalog.refresh(self.database, limit=2, opener=lambda url: next(responses))
        self.assertIsNone(next(responses, None))
        return result

    def records(self):
        with closing(sqlite3.connect(self.database)) as connection:
            connection.row_factory = sqlite3.Row
            return [dict(row) for row in connection.execute(
                "SELECT * FROM source_object_status ORDER BY reset_date, object_key"
            )]

    def test_persistent_reset_qualified_records_and_reappearance(self):
        key = batch(2, 3)
        other = batch(4, 5, "zstd")
        initial = self.scan(
            listing(resets=[RESET], token="next"),
            listing(resets=[OLDER]),
            listing(objects=[(OLDER, key, 10)]),
            listing(objects=[(RESET, key, 20)], token="batch"),
            listing(objects=[(RESET, other, 30)]),
        )
        self.assertEqual(initial["listed_objects"], 3)
        first = self.records()
        self.assertEqual({row["reset_date"] for row in first}, {RESET, OLDER})
        self.assertEqual({row["compression"] for row in first}, {"zstd"})
        self.assertTrue(all(row["first_seen_scan"] == initial["scan_id"] for row in first))
        self.assertTrue(all(row["object_key"] == catalog.archive.PREFIX + row["reset_date"] + "/" + row["relative_key"]
                            for row in first))
        second = self.scan(
            listing(resets=[RESET]),
            listing(objects=[(RESET, key, 21)]),
        )
        self.assertEqual(second["previously_seen_not_listed"], 2)
        latest = self.records()
        self.assertEqual(len(latest), 3)
        present = [row for row in latest if row["listed_in_latest_scan"]]
        self.assertEqual([(row["reset_date"], row["size_bytes"]) for row in present], [(RESET, 21)])
        self.assertEqual(present[0]["first_seen_scan"], initial["scan_id"])
        self.assertEqual(present[0]["last_seen_scan"], second["scan_id"])
        self.assertEqual((present[0]["first_ledger"], present[0]["last_ledger"]), (2, 3))
        third = self.scan(listing(resets=[OLDER, RESET]),
                          listing(objects=[(OLDER, key, 10)]),
                          listing(objects=[(RESET, key, 21), (RESET, other, 30)]))
        self.assertEqual(third["previously_seen_not_listed"], 0)
        self.assertEqual(len(self.records()), 3)
        self.assertTrue(all(row["first_seen_scan"] == initial["scan_id"] for row in self.records()))
        self.assertTrue(all(row["last_seen_scan"] == third["scan_id"] for row in self.records()))

    def test_failed_scan_does_not_advance_or_partially_update(self):
        key = batch(2, 3)
        self.scan(listing(resets=[RESET]), listing(objects=[(RESET, key, 10)]))
        before = self.records()
        with self.assertRaises(catalog.ET.ParseError):
            self.scan(listing(resets=[RESET]),
                      listing(objects=[(RESET, key, 20)], token="next"),
                      io.BytesIO(b"invalid XML"))
        self.assertEqual(self.records(), before)
        report = {"source": catalog.SOURCE, "resets": {RESET: {"batches": [
            {"key": key, "first": 2, "last": 3, "size_bytes": 20},
            {"key": key, "first": 2, "last": 3, "size_bytes": 30},
        ]}}}
        with patch.object(catalog.archive, "inventory", return_value=report):
            with self.assertRaisesRegex(ValueError, "duplicate"):
                catalog.refresh(self.database)
        self.assertEqual(self.records(), before)
        with closing(sqlite3.connect(self.database)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM source_scans").fetchone()[0], 1)
        with self.assertRaisesRegex(ValueError, "all-reset"):
            catalog.refresh(self.database, reset=RESET)

    def test_empty_scan_retains_objects_and_records_success(self):
        self.scan(listing(resets=[RESET]), listing(objects=[(RESET, batch(2, 3), 10)]))
        empty = self.scan(listing())
        self.assertEqual(empty["listed_objects"], 0)
        self.assertEqual(empty["previously_seen_not_listed"], 1)
        self.assertEqual(self.records()[0]["listed_in_latest_scan"], 0)


if __name__ == "__main__":
    unittest.main()
