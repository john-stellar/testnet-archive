"""Offline tests for conservative PostgreSQL backup retention."""

from datetime import datetime, timezone
import fcntl
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from tools.database.retention import DAILY_DAYS, MONTHLY_MONTHS, prune_backups


class BackupRetentionTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.backups = self.root / "primary"
        self.copies = self.root / "independent"
        self.backups.mkdir(mode=0o700)
        self.copies.mkdir(mode=0o700)
        self.backups.chmod(0o700)
        self.copies.chmod(0o700)
        lock_path = self.backups / ".backup.lock"
        lock_path.touch(mode=0o600)
        lock_path.chmod(0o600)
        self.now = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)

    def snapshot(self, root, timestamp, payload=None):
        payload = payload or ("snapshot-" + uuid4().hex).encode()
        name = timestamp.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex
        directory = root / name
        directory.mkdir(mode=0o700)
        dump = directory / "archive.dump"
        dump.write_bytes(payload)
        dump.chmod(0o600)
        manifest = {
            "format": "postgresql-custom",
            "started_at": timestamp.isoformat(),
            "completed_at": timestamp.isoformat(),
            "filename": "archive.dump",
            "size_bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
        }
        manifest_path = directory / "manifest.json"
        manifest_path.write_text(json.dumps(manifest) + "\n", encoding="utf-8")
        manifest_path.chmod(0o600)
        directory.chmod(0o700)
        return name

    def copy_snapshot(self, name):
        source = self.backups / name
        target = self.copies / name
        target.mkdir(mode=0o700)
        for filename in ("archive.dump", "manifest.json"):
            data = (source / filename).read_bytes()
            destination = target / filename
            destination.write_bytes(data)
            destination.chmod(0o600)
        target.chmod(0o700)

    def test_policy_keeps_daily_and_monthly_restore_points(self):
        self.assertEqual(DAILY_DAYS, 35)
        self.assertEqual(MONTHLY_MONTHS, 12)
        today_early = self.snapshot(
            self.backups, datetime(2026, 12, 11, 1, tzinfo=timezone.utc))
        today_latest = self.snapshot(
            self.backups, datetime(2026, 12, 11, 2, tzinfo=timezone.utc))
        yesterday = self.snapshot(
            self.backups, datetime(2026, 12, 10, 1, tzinfo=timezone.utc))
        october_early = self.snapshot(
            self.backups, datetime(2026, 10, 10, 1, tzinfo=timezone.utc))
        october_latest = self.snapshot(
            self.backups, datetime(2026, 10, 28, 1, tzinfo=timezone.utc))
        january_latest = self.snapshot(
            self.backups, datetime(2026, 1, 15, 1, tzinfo=timezone.utc))
        outside_window = self.snapshot(
            self.backups, datetime(2025, 12, 20, 1, tzinfo=timezone.utc))

        report = prune_backups(self.backups, now=self.now)
        self.assertEqual(set(report["keep"]), {
            today_latest, yesterday, october_latest, january_latest})
        self.assertEqual(set(report["eligible"]), {
            today_early, october_early, outside_window})
        self.assertEqual(report["prune"], [])
        self.assertEqual(len(report["blocked"]), 3)

    def test_dry_run_and_apply_require_matching_independent_copies(self):
        self.snapshot(
            self.backups, datetime(2026, 12, 11, 2, tzinfo=timezone.utc))
        old = self.snapshot(
            self.backups, datetime(2025, 12, 20, 1, tzinfo=timezone.utc))
        self.copy_snapshot(old)

        dry_run = prune_backups(
            self.backups, self.copies, now=self.now)
        self.assertEqual(dry_run["prune"], [old])
        self.assertTrue((self.backups / old).is_dir())

        applied = prune_backups(
            self.backups, self.copies, apply=True, now=self.now)
        self.assertEqual(applied["deleted"], [old])
        self.assertFalse((self.backups / old).exists())
        self.assertTrue((self.copies / old).is_dir())

    def test_missing_copy_blocks_deletion(self):
        self.snapshot(
            self.backups, datetime(2026, 12, 11, 2, tzinfo=timezone.utc))
        old = self.snapshot(
            self.backups, datetime(2025, 12, 20, 1, tzinfo=timezone.utc))
        report = prune_backups(
            self.backups, self.copies, apply=True, now=self.now)
        self.assertEqual(report["deleted"], [])
        self.assertEqual(report["blocked"], [{
            "snapshot": old, "reason": "independent-copy-missing"}])
        self.assertTrue((self.backups / old).is_dir())

    def test_mismatched_copy_aborts_before_any_deletion(self):
        self.snapshot(
            self.backups, datetime(2026, 12, 11, 2, tzinfo=timezone.utc))
        first = self.snapshot(
            self.backups, datetime(2025, 12, 20, 1, tzinfo=timezone.utc))
        second = self.snapshot(
            self.backups, datetime(2025, 11, 20, 1, tzinfo=timezone.utc))
        self.copy_snapshot(first)
        self.copy_snapshot(second)
        (self.copies / second / "archive.dump").write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "integrity check failed"):
            prune_backups(self.backups, self.copies, apply=True, now=self.now)
        self.assertTrue((self.backups / first).is_dir())
        self.assertTrue((self.backups / second).is_dir())

    def test_apply_requires_copy_root_and_roots_must_be_separate(self):
        self.snapshot(
            self.backups, datetime(2026, 12, 11, 2, tzinfo=timezone.utc))
        old = self.snapshot(
            self.backups, datetime(2025, 12, 20, 1, tzinfo=timezone.utc))
        with self.assertRaisesRegex(ValueError, "requires"):
            prune_backups(self.backups, apply=True, now=self.now)
        with self.assertRaisesRegex(ValueError, "separate"):
            prune_backups(self.backups, self.backups, now=self.now)
        self.assertTrue((self.backups / old).is_dir())

    def test_corrupt_local_snapshot_fails_closed(self):
        self.snapshot(
            self.backups, datetime(2026, 12, 11, 2, tzinfo=timezone.utc))
        old = self.snapshot(
            self.backups, datetime(2025, 12, 20, 1, tzinfo=timezone.utc))
        (self.backups / old / "archive.dump").write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "integrity check failed"):
            prune_backups(self.backups, self.copies, apply=True, now=self.now)
        self.assertTrue((self.backups / old).is_dir())

    def test_snapshot_lock_prevents_concurrent_retention(self):
        lock_path = self.backups / ".backup.lock"
        lock_path.touch(mode=0o600)
        lock_path.chmod(0o600)
        with lock_path.open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                prune_backups(self.backups, now=self.now)

    def test_symlinked_snapshot_is_rejected(self):
        name = "20251220T010000Z-" + uuid4().hex
        (self.backups / name).symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "Invalid snapshot path"):
            prune_backups(self.backups, self.copies, now=self.now)


if __name__ == "__main__":
    unittest.main()
