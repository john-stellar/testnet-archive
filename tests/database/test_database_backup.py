"""Exercise backup publication and a disposable PostgreSQL restore."""

import configparser
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import database_backup as backups


class BackupTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.env = patch.dict(os.environ, {"PGDATABASE": "archive_fixture"}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)

    def fake_command(self, arguments):
        if arguments[0] == "pg_dump":
            self.assertIn("--no-password", arguments)
            Path(arguments[-1]).write_bytes(b"synthetic dump")
        else:
            self.assertEqual(arguments[:4],
                             ["pg_restore", "--exit-on-error", "--file", os.devnull])
            self.assertEqual(Path(arguments[-1]).read_bytes(), b"synthetic dump")

    def test_success_preserves_previous_snapshots(self):
        with patch.object(backups, "run_command", side_effect=self.fake_command):
            one = backups.backup(self.root)
            two = backups.backup(self.root)
        self.assertNotEqual(one["snapshot"], two["snapshot"])
        for report in (one, two):
            directory = self.root / report["snapshot"]
            raw = (directory / "archive.dump").read_bytes()
            manifest = json.loads((directory / "manifest.json").read_text())
            self.assertEqual(manifest["sha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(manifest["size_bytes"], len(raw))
            self.assertEqual(manifest, {k: v for k, v in report.items() if k != "snapshot"})
            for path in (directory, directory / "archive.dump", directory / "manifest.json"):
                self.assertEqual(path.stat().st_mode & 0o077, 0)
        self.assertEqual(list(self.root.glob(".incomplete-*")), [])

    def test_dump_or_readback_failure_does_not_publish(self):
        with patch.object(backups, "run_command", side_effect=self.fake_command):
            original = backups.backup(self.root)
        for failure in ("pg_dump", "pg_restore"):
            def fail(arguments):
                self.fake_command(arguments)
                if arguments[0] == failure:
                    raise subprocess.CalledProcessError(1, arguments)
            with self.subTest(failure=failure), \
                    patch.object(backups, "run_command", side_effect=fail), \
                    self.assertRaises(subprocess.CalledProcessError):
                backups.backup(self.root)
            self.assertEqual([p.name for p in self.root.iterdir() if p.is_dir()],
                             [original["snapshot"]])
            self.assertEqual((self.root / original["snapshot"] / "archive.dump").read_bytes(),
                             b"synthetic dump")

    def test_missing_identity_permissions_and_lock_fail_closed(self):
        with patch.object(backups, "run_command") as command:
            with patch.dict(os.environ, {}, clear=True), self.assertRaises(ValueError):
                backups.backup(self.root)
            with patch.dict(os.environ, {"PGSERVICE": "ambiguous"}), self.assertRaises(ValueError):
                backups.backup(self.root)
            self.root.chmod(0o755)
            with self.assertRaises(ValueError):
                backups.backup(self.root)
            self.root.chmod(0o700)
            with (self.root / ".backup.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                with self.assertRaises(BlockingIOError):
                    backups.backup(self.root)
            command.assert_not_called()

    def test_empty_dump_and_existing_destination(self):
        def empty(arguments):
            Path(arguments[-1]).touch()
        with patch.object(backups, "run_command", side_effect=empty):
            with self.assertRaisesRegex(ValueError, "Empty"):
                backups.backup(self.root)
        self.assertEqual(list(self.root.glob(".incomplete-*")), [])
        with patch.object(backups, "uuid4", return_value=uuid4()), \
                patch.object(backups, "datetime") as clock, \
                patch.object(backups, "run_command", side_effect=self.fake_command):
            from datetime import datetime, timezone
            clock.now.return_value = datetime(2026, 1, 1, tzinfo=timezone.utc)
            first = backups.backup(self.root)
            with self.assertRaises(FileExistsError):
                backups.backup(self.root)
            self.assertTrue((self.root / first["snapshot"] / "archive.dump").is_file())

    def test_units(self):
        units = ROOT / "deploy" / "systemd"
        timer = configparser.ConfigParser(interpolation=None)
        timer.read(units / "testnet-archive-db-backup.timer")
        self.assertTrue(timer["Timer"].getboolean("Persistent"))
        self.assertEqual(timer["Timer"]["Unit"], "testnet-archive-db-backup.service")
        service = configparser.ConfigParser(interpolation=None)
        service.read(units / "testnet-archive-db-backup.service")
        self.assertEqual(service["Service"]["StateDirectoryMode"], "0700")
        self.assertEqual(service["Service"]["UMask"], "0077")
        self.assertIn("database_backup.py --output %S/testnet-archive-db-backups",
                      service["Service"]["ExecStart"])


@unittest.skipUnless(os.getenv("ARCHIVE_BACKUP_TEST") == "1",
                     "requires isolated PostgreSQL backup CI service")
class BackupRestoreTest(unittest.TestCase):
    def test_real_dump_restore(self):
        # This test creates disposable databases only on the explicitly
        # configured CI PostgreSQL service. Never enable it in production.
        self.assertEqual(os.environ.get("PGHOST"), "127.0.0.1")
        self.assertEqual(os.environ.get("PGDATABASE"), "archive_backup_ci")
        source = "backup_source_" + uuid4().hex
        target = "backup_target_" + uuid4().hex

        def sql(statement, database=None):
            env = os.environ.copy()
            if database:
                env["PGDATABASE"] = database
            return subprocess.check_output(
                ["psql", "-X", "--no-password", "-v", "ON_ERROR_STOP=1",
                 "-At", "-c", statement], env=env, text=True).strip()

        for name in (source, target):
            sql("CREATE DATABASE " + name)
            self.addCleanup(sql, "DROP DATABASE " + name)
        sql("CREATE SCHEMA archive_internal; "
            "CREATE TABLE archive_internal.ledger (id BIGINT PRIMARY KEY, payload BYTEA); "
            "INSERT INTO archive_internal.ledger VALUES (4294967295, decode('00ff', 'hex')); "
            "CREATE SEQUENCE archive_internal.checkpoint START 42; "
            "SELECT nextval('archive_internal.checkpoint')", source)
        with tempfile.TemporaryDirectory() as temp:
            with patch.dict(os.environ, {"PGDATABASE": source}):
                result = backups.backup(Path(temp))
            directory = Path(temp) / result["snapshot"]
            dump = directory / result["filename"]
            self.assertEqual(hashlib.sha256(dump.read_bytes()).hexdigest(), result["sha256"])
            # Later source writes must not appear in the completed snapshot.
            sql("DELETE FROM archive_internal.ledger", source)
            subprocess.run(["pg_restore", "--no-password", "--exit-on-error",
                            "--dbname", target, str(dump)], check=True)
            self.assertEqual(sql("SELECT id, encode(payload, 'hex') "
                                 "FROM archive_internal.ledger", target), "4294967295|00ff")
            self.assertEqual(sql("SELECT nextval('archive_internal.checkpoint')", target), "43")


if __name__ == "__main__":
    unittest.main()
