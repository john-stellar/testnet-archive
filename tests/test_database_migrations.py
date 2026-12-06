"""Test migration ordering offline and transactional behavior on PostgreSQL."""

import os
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from database_migrations import load_migrations, migrate, MIGRATION_DIRECTORY


class MigrationFilesTest(unittest.TestCase):
    def test_repository_migrations(self):
        rows = load_migrations()
        self.assertEqual(rows[0].version, 1)
        self.assertIn("archive_storage_objects", rows[0].sql)
        self.assertEqual(len(rows[0].checksum), 64)

    def test_invalid_sequence_and_names(self):
        for filenames in ([], ["0002-gap.sql"], ["bad.sql"],
                          ["0001-first.sql", "0001-other.sql"]):
            with self.subTest(filenames=filenames), tempfile.TemporaryDirectory() as temp:
                for filename in filenames:
                    (Path(temp) / filename).write_text("SELECT 1;")
                with self.assertRaises(ValueError):
                    load_migrations(temp)


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_MIGRATION_DSN"),
                     "PostgreSQL migration service not configured")
class PostgresMigrationTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        self.connection = psycopg.connect(
            os.environ["ARCHIVE_TEST_MIGRATION_DSN"], autocommit=True)
        self.addCleanup(self.connection.close)
        self.schema = sql.Identifier("migration_" + uuid4().hex)
        self.connection.execute(sql.SQL("CREATE SCHEMA {}").format(self.schema))
        self.addCleanup(self.connection.execute,
                        sql.SQL("DROP SCHEMA {} CASCADE").format(self.schema))
        self.connection.execute(sql.SQL("SET search_path TO {}").format(self.schema))
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.versions = [migration.version for migration in load_migrations()]
        self.next_version = len(self.versions) + 1
        for path in MIGRATION_DIRECTORY.glob("*.sql"):
            (self.directory / path.name).write_bytes(path.read_bytes())

    def test_fresh_install_and_idempotence(self):
        self.assertEqual(migrate(self.connection, self.directory), self.versions)
        self.assertEqual(migrate(self.connection, self.directory), [])
        self.assertEqual(self.connection.execute(
            "SELECT version FROM archive_schema_migrations ORDER BY version").fetchall(),
            [(version,) for version in self.versions])
        self.connection.execute(
            "INSERT INTO archive_storage_objects "
            "(endpoint, bucket, object_key, archive_key, size_bytes) "
            "VALUES ('https://example.test', 'bucket', 'key', 'key', 7)")
        (self.directory / f"{self.next_version:04d}-add-note.sql").write_text(
            "ALTER TABLE archive_storage_objects ADD COLUMN note TEXT;")
        self.assertEqual(migrate(self.connection, self.directory), [self.next_version])
        self.assertEqual(self.connection.execute(
            "SELECT size_bytes, note FROM archive_storage_objects").fetchone(), (7, None))

    def test_legacy_baseline_preserves_data(self):
        self.connection.execute(load_migrations(self.directory)[0].sql, prepare=False)
        self.connection.execute(
            "INSERT INTO archive_storage_objects "
            "(endpoint, bucket, object_key, archive_key, size_bytes) "
            "VALUES ('https://example.test', 'bucket', 'key', 'key', 4)")
        self.assertEqual(migrate(self.connection, self.directory), self.versions)
        self.assertEqual(self.connection.execute(
            "SELECT size_bytes FROM archive_storage_objects").fetchone(), (4,))

    def test_checksum_and_unknown_history_rejected(self):
        migrate(self.connection, self.directory)
        path = next(self.directory.glob("0001-*.sql"))
        original = path.read_bytes()
        path.write_bytes(original + b"\n-- edited\n")
        with self.assertRaisesRegex(ValueError, "history differs"):
            migrate(self.connection, self.directory)
        path.write_bytes(original)
        self.connection.execute(
            "INSERT INTO archive_schema_migrations (version, name, checksum) "
            "VALUES (%s, %s, repeat('0', 64))",
            (self.next_version, f"{self.next_version:04d}-unknown.sql"))
        with self.assertRaisesRegex(ValueError, "history differs"):
            migrate(self.connection, self.directory)

    def test_failed_upgrade_rolls_back_all_pending_changes(self):
        import psycopg
        migrate(self.connection, self.directory)
        (self.directory / f"{self.next_version:04d}-add-note.sql").write_text(
            "ALTER TABLE archive_storage_objects ADD COLUMN note TEXT;")
        (self.directory / f"{self.next_version + 1:04d}-broken.sql").write_text(
            "SELECT * FROM missing_table;")
        with self.assertRaises(psycopg.Error):
            migrate(self.connection, self.directory)
        self.assertEqual(self.connection.execute(
            "SELECT version FROM archive_schema_migrations ORDER BY version").fetchall(),
            [(version,) for version in self.versions])
        self.assertEqual(self.connection.execute(
            "SELECT count(*) FROM information_schema.columns "
            "WHERE table_schema = current_schema() "
            "AND table_name = 'archive_storage_objects' AND column_name = 'note'"
        ).fetchone(), (0,))
        (self.directory / f"{self.next_version + 1:04d}-broken.sql").write_text("SELECT 1;")
        self.assertEqual(migrate(self.connection, self.directory),
                         [self.next_version, self.next_version + 1])

    def test_import_job_and_batch_constraints(self):
        import psycopg

        migrate(self.connection, self.directory)
        db = self.connection
        job = db.execute(
            "INSERT INTO import_jobs (scan_id, total_objects) VALUES (7, 2) "
            "RETURNING id, state, next_object").fetchone()
        self.assertEqual(job[1:], ("queued", 0))
        insert = (
            "INSERT INTO import_batches "
            "(job_id, total_objects, batch_index, reset_date, object_key, "
            "first_ledger, last_ledger, size_bytes) "
            "VALUES (%s, %s, %s, '2026-01-01', %s, %s, %s, %s)")
        db.execute(insert, (job[0], 2, 0, "batch-a", 2, 10, 100))
        db.execute(insert, (job[0], 2, 1, "batch-b", 11, 20, 200))
        with self.assertRaises(psycopg.errors.UniqueViolation):
            db.execute(insert, (job[0], 2, 0, "batch-c", 21, 30, 100))
        with self.assertRaises(psycopg.errors.CheckViolation):
            db.execute(insert, (job[0], 2, 2, "batch-c", 21, 30, 100))
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            db.execute(insert, (job[0], 3, 2, "batch-c", 21, 30, 100))
        other = db.execute(
            "INSERT INTO import_jobs (scan_id, total_objects) VALUES (7, 1) "
            "RETURNING id").fetchone()[0]
        with self.assertRaises(psycopg.errors.CheckViolation):
            db.execute(insert, (other, 1, 0, "bad", 10, 2, 100))
        with self.assertRaises(psycopg.errors.CheckViolation):
            db.execute(insert, (other, 1, 0, "bad", 2, 10, 0))
        db.execute(insert, (other, 1, 0, "batch-a", 2, 10, 100))
        with self.assertRaises(psycopg.errors.CheckViolation):
            db.execute("UPDATE import_jobs SET state = 'completed' WHERE id = %s",
                       (job[0],))
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            db.execute("DELETE FROM import_jobs WHERE id = %s", (job[0],))
        with db.transaction():
            db.execute("UPDATE import_batches SET state = 'completed', attempts = 1 "
                       "WHERE job_id = %s AND batch_index = 0", (job[0],))
            db.execute("UPDATE import_jobs SET state = 'running', next_object = 1 "
                       "WHERE id = %s", (job[0],))
        self.assertEqual(db.execute(
            "SELECT batch_index, state FROM import_batches WHERE job_id = %s "
            "ORDER BY batch_index", (job[0],)).fetchall(),
            [(0, "completed"), (1, "queued")])
        self.assertEqual(migrate(db, self.directory), [])
