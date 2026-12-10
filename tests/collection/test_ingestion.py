"""Exercise ingestion components without loading or invoking CLI scripts."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))

import collection_ingestion as ingestion
import reset_ingestion


class CollectionIngestionTests(unittest.TestCase):
    def test_listed_object_passes_limits_and_rechecks_to_collector(self):
        opener, sleeper = object(), object()
        with patch.object(ingestion.archive, "collect", return_value={"reused": True}) as collect:
            result = ingestion.collect_listed_object(
                "root", "2025-01-01", "fffffffd--2.xdr.zst", 10, 20, 100,
                opener=opener, attempts=2, sleep=sleeper)
            self.assertEqual(result, {"reused": True})
            collect.assert_called_once_with(
                "2025-01-01", "fffffffd--2.xdr.zst", "root", 20, opener,
                attempts=2, max_decoded_bytes=100, sleep=sleeper,
                recheck_existing=True, expected_size=10)
        with patch.object(ingestion.archive, "collect") as collect:
            with self.assertRaisesRegex(ValueError, "download limit"):
                ingestion.collect_listed_object("root", "2025-01-01",
                                                "fffffffd--2.xdr.zst", 21, 20, 100)
            collect.assert_not_called()

    def test_bulk_and_queued_ingestion_share_listed_object_component(self):
        date, key = "2025-01-01", "fffffffd--2.xdr.zst"
        entry = {"key": key, "first": 2, "last": 2, "size_bytes": 10}
        obj = {"reset_date": date, "object_key": ingestion.archive.PREFIX + date + "/" + key,
               "first_ledger": 2, "last_ledger": 2, "size_bytes": 10}
        with tempfile.TemporaryDirectory() as root, \
                patch.object(ingestion.archive, "all_entries", return_value=[entry]), \
                patch.object(ingestion, "collect_listed_object", return_value={"reused": True}) as collect:
            report = ingestion.collect_bulk(root, date, max_bytes=20, max_decoded_bytes=100)
            self.assertEqual((report["reused"], report["failed"]), (1, 0))
            ingestion.collect_object(Path(root), obj, 20, 100)
            self.assertEqual(collect.call_count, 2)
            self.assertEqual(collect.call_args.args, (Path(root), date, key, 10, 20, 100))
            obj["last_ledger"] = 3
            with self.assertRaisesRegex(ValueError, "bounds changed"):
                ingestion.collect_object(Path(root), obj, 20, 100)
            self.assertEqual(collect.call_count, 2)

    def test_reset_component_can_be_called_without_cli(self):
        with tempfile.TemporaryDirectory() as root, \
                patch.object(reset_ingestion.galexie, "list_resets",
                             return_value={"entries": []}):
            with self.assertRaisesRegex(ValueError, "no public reset"):
                reset_ingestion.poll(Path(root))
            self.assertFalse((Path(root) / ".reset-collection.lock").exists())


if __name__ == "__main__":
    unittest.main()
