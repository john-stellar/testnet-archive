"""Test database recovery safeguards and a disposable PostgreSQL round trip."""

import hashlib
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location("restore_database", TOOLS / "restore-database.py")
recovery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recovery)
from database_migrations import load_migrations, migrate


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class RestoreGuardTest(unittest.TestCase):
    def test_invalid_names_and_unpinned_or_wrong_format_fail_before_clients(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(recovery, "run_client") as run:
            source = Path(folder) / "backup"
            source.write_bytes(b"PGDMPfixture")
            for target in ("postgres", "template0", "template1", "-bad", "a=b",
                           "postgresql://host/db", "a" * 64):
                with self.subTest(target=target), self.assertRaises(ValueError):
                    recovery.restore(source, digest(source), target)
            for pin in ("short", "0" * 64):
                with self.assertRaises(ValueError):
                    recovery.restore(source, pin, "recovered")
            source.write_bytes(b"plain SQL")
            with self.assertRaises(ValueError):
                recovery.restore(source, digest(source), "recovered")
            run.assert_not_called()

    def test_failed_create_never_attempts_restore(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(recovery, "run_client") as run:
            source = Path(folder) / "backup"
            source.write_bytes(b"PGDMPfixture")
            run.side_effect = [None, subprocess.CalledProcessError(1, "createdb")]
            with self.assertRaises(subprocess.CalledProcessError):
                recovery.restore(source, digest(source), "recovered")
            self.assertEqual([call.args[0] for call in run.call_args_list],
                             ["pg_restore", "createdb"])

    def test_verified_staging_and_atomic_restore(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(recovery, "run_client") as run:
            source = Path(folder) / "backup"
            original = b"PGDMPfixture"
            source.write_bytes(original)

            def client(*args):
                if args[0] == "pg_restore":
                    staged = Path(args[-1])
                    self.assertEqual(staged.read_bytes(), original)
                    self.assertNotEqual(staged, source)
                    source.write_bytes(b"changed")
                if "--single-transaction" in args:
                    self.assertIn("--exit-on-error", args)
                    self.assertIn("--dbname=recovered", args)
                    raise subprocess.CalledProcessError(1, args[0])

            run.side_effect = client
            with self.assertRaisesRegex(RuntimeError, "quarantine"):
                recovery.restore(source, digest(source), "recovered")
            self.assertEqual([call.args[0] for call in run.call_args_list],
                             ["pg_restore", "createdb", "pg_restore"])
            self.assertFalse(Path(run.call_args.args[-1]).exists())


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_RESTORE") == "1",
                     "Disposable PostgreSQL restore service not configured")
class PostgresRestoreTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql

        self.admin = psycopg.connect(dbname="postgres", autocommit=True)
        self.addCleanup(self.admin.close)
        self.names = ["restore_" + uuid4().hex for _ in range(3)]
        for name in self.names:
            self.addCleanup(self.admin.execute, sql.SQL("DROP DATABASE IF EXISTS {}").format(
                sql.Identifier(name)))
        self.source, self.target, self.failed = self.names
        self.admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(
            sql.Identifier(self.source)))
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.dump = Path(self.folder.name) / "archive.dump"
        self.connect = psycopg.connect

    def dump_source(self, *options):
        subprocess.run(["pg_dump", "--no-password", "--format=custom",
                        "--dbname=" + self.source, "--file=" + str(self.dump), *options],
                       check=True)

    def exists(self, name):
        return self.admin.execute("SELECT EXISTS (SELECT FROM pg_database WHERE datname=%s)",
                                  (name,)).fetchone()[0]

    def test_restore_archive_rows_constraints_sequences_and_migration_history(self):
        import psycopg

        with self.connect(dbname=self.source, autocommit=True) as connection:
            self.assertEqual(migrate(connection), [row.version for row in load_migrations()])
            connection.execute(
                "INSERT INTO archive_storage_objects "
                "(endpoint, bucket, object_key, archive_key, size_bytes) "
                "VALUES ('https://example.test', 'bucket', 'key', 'reset/key', 17)")
            connection.execute("CREATE TABLE restore_probe (id bigint GENERATED ALWAYS AS "
                               "IDENTITY PRIMARY KEY, payload bytea NOT NULL)")
            connection.execute("INSERT INTO restore_probe (payload) VALUES (%s)", (b"\x00\xff",))
            history = connection.execute(
                "SELECT version, name, checksum, applied_at FROM archive_schema_migrations "
                "ORDER BY version").fetchall()

        self.dump_source()
        pin = digest(self.dump)
        with self.assertRaises(ValueError):
            recovery.restore(self.dump, "0" * 64, self.target)
        self.assertFalse(self.exists(self.target))
        recovery.restore(self.dump, pin, self.target)
        with self.connect(dbname=self.target, autocommit=True) as connection:
            self.assertEqual(connection.execute(
                "SELECT archive_key, size_bytes FROM archive_storage_objects").fetchall(),
                [("reset/key", 17)])
            self.assertEqual(connection.execute(
                "SELECT version, name, checksum, applied_at FROM archive_schema_migrations "
                "ORDER BY version").fetchall(), history)
            self.assertEqual(migrate(connection), [])
            self.assertEqual(connection.execute("SELECT * FROM restore_probe").fetchall(),
                             [(1, b"\x00\xff")])
            self.assertEqual(connection.execute(
                "INSERT INTO restore_probe (payload) VALUES (%s) RETURNING id",
                (b"next",)).fetchone(), (2,))
            with self.assertRaises(psycopg.errors.NotNullViolation):
                connection.execute("INSERT INTO restore_probe (payload) VALUES (NULL)")
        with self.assertRaises(subprocess.CalledProcessError):
            recovery.restore(self.dump, pin, self.target)
        with self.connect(dbname=self.target) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM restore_probe").fetchone(),
                             (2,))
        with self.connect(dbname=self.source) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM restore_probe").fetchone(),
                             (1,))

        # A valid but data-only archive cannot be restored into a fresh database.
        self.dump_source("--data-only")
        with self.assertRaisesRegex(RuntimeError, "quarantine"):
            recovery.restore(self.dump, digest(self.dump), self.failed)
        self.assertTrue(self.exists(self.failed))
        with self.connect(dbname=self.failed) as connection:
            self.assertEqual(connection.execute(
                "SELECT to_regclass('public.archive_storage_objects')").fetchone(), (None,))
