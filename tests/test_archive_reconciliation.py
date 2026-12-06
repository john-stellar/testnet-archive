"""Offline reconciliation tests against checkpointed jobs and real local storage."""

import importlib.util
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
from object_storage import LocalObjectStorage, ObjectInfo
import testnet_archive as archive

spec = importlib.util.spec_from_file_location("reconcile_archive", TOOLS / "reconcile-archive.py")
reconciliation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reconciliation)


class ReconciliationTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.database = root / "jobs.sqlite"
        storage = root / "archive"
        storage.mkdir()
        self.storage = LocalObjectStorage(storage)
        with sqlite3.connect(self.database) as db:
            db.execute("""CREATE TABLE import_jobs (
                id INTEGER PRIMARY KEY, scan_id INTEGER, objects TEXT,
                total_objects INTEGER, next_object INTEGER, state TEXT)""")

    def row(self, reset="2025-06-18", size=3):
        return {"reset_date": reset,
                "object_key": archive.PREFIX + reset + "/FFFFFFFD--2.xdr.zst",
                "first_ledger": 2, "last_ledger": 2, "size_bytes": size}

    def job(self, rows, completed):
        with sqlite3.connect(self.database) as db:
            db.execute("INSERT INTO import_jobs VALUES (NULL, 1, ?, ?, ?, 'paused')",
                       (json.dumps(rows), len(rows), completed))

    def keys(self, row):
        reset = row["reset_date"]
        relative = row["object_key"].split("/")[-1]
        folder = archive.backup_path(reset, relative)
        return ((folder / relative).as_posix(),
                (folder / (relative + ".backref.json")).as_posix())

    def put(self, key, data):
        self.storage.put(key, io.BytesIO(data))

    def report(self):
        return reconciliation.reconcile(self.database, self.storage)

    def test_checkpointed_pairs_and_repeated_jobs(self):
        first, second = self.row(), self.row("2025-08-14")
        self.job([first, second], 1)
        self.job([first], 1)
        artifact, manifest = self.keys(first)
        self.put(artifact, b"abc")
        self.put(manifest, b"{}")
        before = self.database.read_bytes()
        report = self.report()
        self.assertTrue(report["clean"])
        self.assertEqual(report["matching_batches"], 1)
        self.assertEqual(report["stored_objects"], 2)
        self.assertEqual(before, self.database.read_bytes())

    def test_missing_mismatch_and_untracked(self):
        first, second = self.row(), self.row("2025-08-14")
        self.job([first, second], 2)
        artifact, manifest = self.keys(first)
        self.put(artifact, b"wrong")
        self.put("manual-import", b"x")
        report = self.report()
        self.assertFalse(report["clean"])
        self.assertEqual(report["untracked_objects"], ["manual-import"])
        self.assertEqual(report["problems"][0]["issues"],
                         ["artifact_size_mismatch", "missing_manifest"])
        self.assertEqual(report["problems"][1]["issues"],
                         ["missing_artifact", "missing_manifest"])

    def test_conflicting_records_and_invalid_manifest_size(self):
        first = self.row()
        self.job([first], 1)
        self.job([self.row(size=4)], 1)
        artifact, manifest = self.keys(first)
        self.put(artifact, b"abc")
        self.put(manifest, b"")
        report = self.report()
        self.assertEqual(report["problems"][0]["issues"],
                         ["conflicting_database_sizes", "invalid_manifest_size"])
        self.assertEqual(report["problems"][0]["jobs"], [1, 2])

    def test_unfinished_object_is_untracked_not_missing(self):
        first = self.row()
        self.job([first], 0)
        self.assertTrue(self.report()["clean"])
        self.put(self.keys(first)[0], b"abc")
        self.assertEqual(self.report()["untracked_objects"], [self.keys(first)[0]])

    def test_invalid_database_and_incomplete_listing_fail_closed(self):
        self.job([self.row()], 2)
        with self.assertRaisesRegex(ValueError, "Invalid checkpoint"):
            self.report()
        with sqlite3.connect(self.database) as db:
            db.execute("DELETE FROM import_jobs")

        class InterruptedStorage:
            def list(self):
                yield ObjectInfo("one", 1)
                raise OSError("listing interrupted")

        with self.assertRaisesRegex(OSError, "listing interrupted"):
            reconciliation.reconcile(self.database, InterruptedStorage())
        with self.assertRaises(sqlite3.Error):
            reconciliation.reconcile(self.database.with_name("missing"), self.storage)


if __name__ == "__main__":
    unittest.main()
