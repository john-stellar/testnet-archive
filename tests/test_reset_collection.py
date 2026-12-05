import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import importlib
watch = importlib.import_module("reset-collection")
import testnet_archive as galexie
import testnet_backref as backref

OLD = "2025-01-01"
NEW = "2025-04-01"
NEXT = "2025-07-01"
KEY = "fffffffd--2-3.xdr.zst"
LATE = "fffffffb--4-5.xdr.zst"
DATA = b"synthetic archive bytes"


class ResetCollectionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.visible = [OLD]
        self.listings = {OLD: [KEY], NEW: [KEY], NEXT: [KEY]}
        self.calls = []
        self.fail = set()
        self.patches = [
            patch.object(galexie, "list_resets", side_effect=lambda **kw: {
                "entries": [{"reset_date": date} for date in self.visible]}),
            patch.object(galexie, "all_entries", side_effect=self.list_objects),
            patch.object(galexie, "collect", side_effect=self.collect),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

    def list_objects(self, date, **kwargs):
        return [{"key": key, "size_bytes": len(DATA)} for key in self.listings[date]]

    def collect(self, date, key, root, max_bytes, **kwargs):
        self.calls.append((date, key))
        if (date, key) in self.fail:
            raise OSError("temporary download failure")
        folder = root / galexie.backup_path(date, key)
        folder.mkdir(parents=True)
        artifact = folder / Path(key).name
        artifact.write_bytes(DATA)
        source, first, last = galexie.object_key(date, key)
        record = backref.make_manifest(artifact, date, "s3://aws-public-blockchain/" + source,
                                       first, last)
        (folder / (artifact.name + ".backref.json")).write_text(json.dumps(record))

    def test_rollover_keeps_previous_history_and_collects_late_exports(self):
        first = watch.poll(self.root)
        self.assertEqual(first["new_reset_dates"], [])
        self.assertEqual(first["downloaded"], 1)
        old = self.root / galexie.backup_path(OLD, KEY) / KEY
        before = old.read_bytes()
        self.visible = [NEW, OLD]
        self.listings[OLD].append(LATE)
        second = watch.poll(self.root)
        self.assertEqual(second["new_reset_dates"], [NEW])
        self.assertEqual(second["downloaded"], 2)
        self.assertEqual(self.calls, [(OLD, KEY), (OLD, LATE), (NEW, KEY)])
        self.assertEqual(old.read_bytes(), before)
        self.assertTrue((self.root / galexie.backup_path(NEW, KEY) / KEY).is_file())
        third = watch.poll(self.root)
        self.assertEqual(third["new_reset_dates"], [])
        self.assertEqual(third["already_saved"], 3)
        self.assertEqual(len(self.calls), 3)

    def test_restarts_keep_missing_keys_and_multiple_new_epochs(self):
        self.fail.add((OLD, KEY))
        self.assertEqual(watch.poll(self.root)["failed"], 1)
        self.visible = [NEW, NEXT]
        self.listings[OLD] = []
        self.fail.clear()
        report = watch.poll(self.root, max_batches=1)
        self.assertEqual(report["new_reset_dates"], [NEW, NEXT])
        self.assertEqual(report["missing_prefixes"], [OLD])
        self.assertEqual(report["pending"], 2)
        self.assertEqual(self.calls[-1], (OLD, KEY))
        report = watch.poll(self.root)
        self.assertEqual(report["downloaded"], 2)
        self.assertEqual(report["pending"], 0)
        self.visible = [OLD]
        report = watch.poll(self.root)
        self.assertEqual(report["latest_observed_reset"], NEXT)
        self.assertEqual(report["new_reset_dates"], [])
        self.assertEqual(report["tracked_resets"], [OLD, NEW, NEXT])

    def test_corrupt_existing_backup_is_not_replaced(self):
        watch.poll(self.root)
        artifact = self.root / galexie.backup_path(OLD, KEY) / KEY
        artifact.write_bytes(b"corrupt")
        self.visible = [OLD, NEW]
        report = watch.poll(self.root)
        self.assertEqual(report["failed"], 1)
        self.assertEqual(report["downloaded"], 1)
        self.assertEqual(artifact.read_bytes(), b"corrupt")
        self.assertEqual(self.calls.count((OLD, KEY)), 1)

    def test_discovery_failure_does_not_erase_state(self):
        watch.poll(self.root)
        state = self.root / watch.STATE
        before = state.read_bytes()
        self.visible = []
        with self.assertRaises(ValueError):
            watch.poll(self.root)
        self.assertEqual(state.read_bytes(), before)
        self.assertFalse((self.root / ".reset-collection.lock").exists())

    def test_listing_failure_keeps_transition_and_allows_new_collection(self):
        watch.poll(self.root)
        self.visible = [OLD, NEW]
        with patch.object(galexie, "all_entries", side_effect=[
            OSError("old listing unavailable"), self.list_objects(NEW)
        ]):
            report = watch.poll(self.root)
        self.assertEqual(report["new_reset_dates"], [NEW])
        self.assertEqual(report["downloaded"], 1)
        self.assertEqual(report["failed"], 1)
        self.assertEqual(watch.poll(self.root)["tracked_resets"], [OLD, NEW])

    def test_existing_lock_refuses_concurrent_poll(self):
        (self.root / ".reset-collection.lock").mkdir()
        with self.assertRaises(FileExistsError):
            watch.poll(self.root)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
