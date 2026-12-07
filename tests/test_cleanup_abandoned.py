import fcntl
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import cleanup_abandoned as cleanup


class CleanupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.old = time.time() - 3 * 86400

    def age(self, *paths):
        for path in paths:
            os.utime(path, (self.old, self.old))

    def test_archive_dry_run_and_apply(self):
        parent = self.root / "2024-12-18"
        parent.mkdir()
        name = "fffffffd--2.xdr.zst"
        stage = parent / ("." + name + ".partial-abcdefgh")
        stage.mkdir()
        artifact = stage / name
        artifact.write_bytes(b"partial")
        lock = parent / ("." + name + ".lock")
        lock.mkdir()
        final = parent / (name + ".backup")
        final.mkdir()
        (final / name).write_bytes(b"published")
        self.age(artifact, stage, lock, final)
        preview = cleanup.local_cleanup(self.root, "archive")
        self.assertEqual(len(preview["paths"]), 2)
        self.assertTrue(stage.exists())
        with self.assertRaises(ValueError):
            cleanup.local_cleanup(self.root, "archive", apply=True)
        result = cleanup.local_cleanup(self.root, "archive", apply=True, writers_stopped=True)
        self.assertEqual(result["paths"], preview["paths"])
        self.assertFalse(stage.exists())
        self.assertFalse(lock.exists())
        self.assertEqual((final / name).read_bytes(), b"published")

    def test_young_or_unknown_stage_blocks_lock(self):
        parent = self.root / "2024-12-18"
        parent.mkdir()
        name = "fffffffd--2.xdr.zst"
        stage = parent / ("." + name + ".partial-abcdefgh")
        stage.mkdir()
        lock = parent / ("." + name + ".lock")
        lock.mkdir()
        self.age(lock)
        self.assertEqual(cleanup.local_cleanup(self.root, "archive")["paths"], [])
        (stage / "unknown").write_bytes(b"keep")
        self.age(stage, stage / "unknown")
        self.assertEqual(cleanup.local_cleanup(self.root, "archive", apply=True,
                                               writers_stopped=True)["paths"], [])
        self.assertTrue(lock.exists())

    def test_object_stages_and_links(self):
        nested = self.root / "prefix"
        nested.mkdir()
        stage = nested / ".object-stage-abcdefgh"
        stage.write_bytes(b"partial")
        published = nested / "published"
        published.write_bytes(b"complete")
        linked = nested / ".object-stage-ijklmnop"
        os.link(published, linked)
        symlink = nested / ".object-stage-qrstuvwx"
        symlink.symlink_to(published)
        self.age(stage, published)
        result = cleanup.local_cleanup(self.root, "objects", apply=True, writers_stopped=True)
        self.assertEqual(result["paths"], ["prefix/.object-stage-abcdefgh"])
        self.assertTrue(linked.exists())
        self.assertTrue(symlink.is_symlink())
        self.assertEqual(published.read_bytes(), b"complete")

    def test_database_staging_only(self):
        stage = self.root / ".incomplete-abcdefgh"
        stage.mkdir()
        dump = stage / "archive.dump"
        dump.write_bytes(b"partial")
        final = self.root / "20260101T000000Z-final"
        final.mkdir()
        self.age(dump, stage, final)
        self.assertEqual(cleanup.local_cleanup(self.root, "database", apply=True,
                                               writers_stopped=True)["paths"], [stage.name])
        self.assertTrue(final.exists())

    def test_active_maintenance_lock_blocks_apply(self):
        with (self.root / ".scheduled.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_SH)
            with self.assertRaises(BlockingIOError):
                cleanup.local_cleanup(self.root, "archive", apply=True,
                                      writers_stopped=True)

    def test_symlinked_stage_blocks_reservation(self):
        parent = self.root / "2024-12-18"
        parent.mkdir()
        name = "fffffffd--2.xdr.zst"
        lock = parent / ("." + name + ".lock")
        lock.mkdir()
        self.age(lock)
        (parent / ("." + name + ".partial-abcdefgh")).symlink_to(self.root)
        self.assertEqual(cleanup.local_cleanup(self.root, "archive", apply=True,
                                               writers_stopped=True)["paths"], [])
        self.assertTrue(lock.exists())

    def test_multipart_scoped_paginated_and_dry_run(self):
        client = Mock()
        old = datetime.now(timezone.utc) - timedelta(days=3)
        young = datetime.now(timezone.utc)
        client.get_paginator.return_value.paginate.return_value = [
            {"Uploads": [{"Key": "archive/a", "UploadId": "old", "Initiated": old}]},
            {"Uploads": [{"Key": "archive/a", "UploadId": "new", "Initiated": young}]},
        ]
        args = (client, "bucket", "archive/", "123456789012")
        preview = cleanup.multipart_cleanup(*args)
        self.assertEqual(preview["uploads"], [{"key": "archive/a", "upload_id": "old"}])
        client.abort_multipart_upload.assert_not_called()
        with self.assertRaises(ValueError):
            cleanup.multipart_cleanup(*args, apply=True)
        cleanup.multipart_cleanup(*args, apply=True, writers_stopped=True)
        client.get_paginator.return_value.paginate.assert_called_with(
            Bucket="bucket", ExpectedBucketOwner="123456789012", Prefix="archive/")
        client.abort_multipart_upload.assert_called_once_with(
            Bucket="bucket", ExpectedBucketOwner="123456789012", Key="archive/a", UploadId="old")
        client.delete_object.assert_not_called()

    def test_multipart_bad_listing_never_aborts(self):
        client = Mock()
        old = datetime.now(timezone.utc) - timedelta(days=3)
        client.get_paginator.return_value.paginate.return_value = [
            {"Uploads": [{"Key": "archive/a", "UploadId": "old", "Initiated": old}]},
            {"Uploads": [{"Key": "other/a", "UploadId": "bad", "Initiated": old}]},
        ]
        with self.assertRaises(ValueError):
            cleanup.multipart_cleanup(client, "bucket", "archive/", "123456789012",
                                      apply=True, writers_stopped=True)
        client.abort_multipart_upload.assert_not_called()


if __name__ == "__main__":
    unittest.main()
