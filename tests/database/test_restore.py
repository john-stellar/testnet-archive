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

TOOLS = Path(__file__).resolve().parents[2] / "tools"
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

    def test_recover_after_complete_primary_host_loss(self):
        """Recover independent backups together, not from the surviving primary."""
        import json
        import shutil
        import sqlite3
        import zipfile
        from contextlib import closing
        from urllib.parse import urlencode

        import tools
        from tools.database.backup import backup
        from tools.import_jobs import JobStore, run_next
        from api.download import resolve_download

        # This is a disposable CI database and a private temporary filesystem.
        self.assertIn(os.environ.get("PGHOST"), ("localhost", "127.0.0.1"))
        self.assertNotIn("PGSERVICE", os.environ)
        root = Path(self.folder.name)
        primary, independent, recovered = (root / name for name in
                                           ("primary", "independent", "recovered"))
        for directory in (primary, independent, recovered):
            directory.mkdir(mode=0o700)

        def load_tool(name, path):
            spec = importlib.util.spec_from_file_location(name, path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module

        replica = load_tool("dr_replica", TOOLS / "replicate-archive.py")
        configuration = load_tool("dr_configuration",
                                  TOOLS / "development/infrastructure-backup.py")
        pins = replica.pins
        reset, key = "2026-05-01", "FFFFFFFF--0-15/FFFFFFFD--2-3.xdr.zst"
        payload = b"synthetic retained bytes"
        artifact_path, manifest_path = pins.backup_paths(reset, key)
        archive = primary / "archive"
        artifact = archive / artifact_path
        manifest = archive / manifest_path
        artifact.parent.mkdir(parents=True)
        artifact.write_bytes(payload)
        object_name, first, last = pins.archive.object_key(reset, key)
        manifest.write_text(json.dumps(pins.backref.make_manifest(
            artifact, reset, "s3://aws-public-blockchain/" + object_name,
            first, last)), encoding="utf-8")
        artifact_pin, manifest_pin = digest(artifact), digest(manifest)
        catalog = independent / "pins.json"
        catalog.write_text(json.dumps({"schema": pins.SCHEMA, "entries": [{
            "reset_date": reset, "key": key, "artifact_sha256": artifact_pin,
            "manifest_sha256": manifest_pin,
        }]}), encoding="utf-8")
        catalog_pin = digest(catalog)
        self.assertEqual(replica.replicate(archive, independent / "archive",
                                          catalog, catalog_pin)["failed"], 0)

        with self.connect(dbname=self.source, autocommit=True) as connection:
            migrate(connection)
            connection.execute(
                "INSERT INTO archive_storage_objects "
                "(endpoint, bucket, object_key, archive_key, size_bytes) "
                "VALUES (%s, %s, %s, %s, %s)",
                ("https://example.test", "preservation", key, reset + "/" + key,
                 len(payload)))
            migration_history = connection.execute(
                "SELECT version, checksum FROM archive_schema_migrations "
                "ORDER BY version").fetchall()
        with patch.dict(os.environ, {"PGDATABASE": self.source}):
            report = backup(independent)
        dump = independent / report["snapshot"] / report["filename"]
        dump_pin = report["sha256"]

        queue = JobStore(primary / "jobs.sqlite", clock=lambda: 1000, lease_seconds=30)
        objects = [{"object_key": "first"}, {"object_key": "second"}]
        job_id = queue.enqueue({"scan_id": 42, "objects": objects})["id"]
        claim, _ = queue.claim()
        queue.boundary(job_id, token=claim["lease_token"], completed=True)
        queue_backup = independent / "jobs.sqlite"
        with queue.connection() as source, closing(sqlite3.connect(queue_backup)) as target:
            source.backup(target)
        queue_pin = digest(queue_backup)

        release = TOOLS.parent
        config_zip = independent / "configuration.zip"
        config_manifest = configuration.snapshot(release, "HEAD", config_zip)
        config_pin = digest(config_zip)
        # Retain a representative frontend release file outside the primary.
        frontend = independent / "index.html"
        frontend.write_bytes(subprocess.check_output(
            ["git", "-C", str(release), "show", config_manifest["commit"] + ":web/index.html"]))
        frontend_pin = digest(frontend)
        shutil.copyfile(frontend, primary / "index.html")

        # Destroy only the synthetic primary host's data and its unique database.
        # No production endpoint, provider credentials, or live DNS is involved.
        shutil.rmtree(primary)
        from psycopg import sql
        self.admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(self.source)))
        self.assertFalse(primary.exists())
        self.assertFalse(self.exists(self.source))

        # Start from independent snapshots and independently retained digests.
        self.assertEqual(digest(config_zip), config_pin)
        self.assertEqual(configuration.verify(config_zip), config_manifest)
        with zipfile.ZipFile(config_zip) as zipped:
            for name, metadata in config_manifest["files"].items():
                destination = recovered / "config" / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(zipped.read(name))
                destination.chmod(int(metadata["mode"], 8) & 0o777)
                self.assertEqual(digest(destination), metadata["sha256"])
        self.assertEqual(digest(frontend), frontend_pin)
        shutil.copyfile(frontend, recovered / "index.html")
        self.assertEqual(digest(recovered / "index.html"), frontend_pin)

        restored_archive = recovered / "archive"
        self.assertEqual(replica.replicate(independent / "archive", restored_archive,
                                          catalog, catalog_pin)["failed"], 0)
        self.assertEqual(digest(restored_archive / artifact_path), artifact_pin)
        self.assertEqual(digest(restored_archive / manifest_path), manifest_pin)
        recovery.restore(dump, dump_pin, self.target)
        with self.connect(dbname=self.target, autocommit=True) as connection:
            self.assertEqual(connection.execute(
                "SELECT archive_key, size_bytes FROM archive_storage_objects").fetchall(),
                [(reset + "/" + key, len(payload))])
            self.assertEqual(connection.execute(
                "SELECT version, checksum FROM archive_schema_migrations "
                "ORDER BY version").fetchall(), migration_history)
            self.assertEqual(migrate(connection), [])

        self.assertEqual(digest(queue_backup), queue_pin)
        shutil.copyfile(queue_backup, recovered / "jobs.sqlite")
        restored_queue = JobStore(recovered / "jobs.sqlite", clock=lambda: 1031)
        self.assertEqual(restored_queue.get(job_id)["next_object"], 1)
        processed = []
        self.assertEqual(run_next(restored_queue, processed.append)["state"], "completed")
        self.assertEqual(processed, objects[1:])
        self.assertEqual(digest(queue_backup), queue_pin)

        # The same public reference resolves against a new origin only after
        # verifying the retained artifact and restoring its catalog record.
        published = [{"reset": reset, "key": key, "verified": True,
                      "sha256": artifact_pin, "size_bytes": len(payload)}]
        query = urlencode({"reset": reset, "key": key})
        self.assertEqual(resolve_download(query, published, "https://replacement.example.com"),
                         "https://replacement.example.com/" + reset + "/" + key)
        self.assertEqual((restored_archive / artifact_path).read_bytes(), payload)
        self.assertFalse(primary.exists())
        self.assertFalse(self.exists(self.source))

