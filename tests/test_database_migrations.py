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
        first = load_migrations()[0]
        (self.directory / first.name).write_bytes((MIGRATION_DIRECTORY / first.name).read_bytes())

    def test_fresh_install_and_idempotence(self):
        self.assertEqual(migrate(self.connection, self.directory), [1])
        self.assertEqual(migrate(self.connection, self.directory), [])
        self.assertEqual(self.connection.execute(
            "SELECT version FROM archive_schema_migrations").fetchall(), [(1,)])
        self.connection.execute(
            "INSERT INTO archive_storage_objects "
            "(endpoint, bucket, object_key, archive_key, size_bytes) "
            "VALUES ('https://example.test', 'bucket', 'key', 'key', 7)")
        (self.directory / "0002-add-note.sql").write_text(
            "ALTER TABLE archive_storage_objects ADD COLUMN note TEXT;")
        self.assertEqual(migrate(self.connection, self.directory), [2])
        self.assertEqual(self.connection.execute(
            "SELECT size_bytes, note FROM archive_storage_objects").fetchone(), (7, None))

    def test_legacy_baseline_preserves_data(self):
        self.connection.execute(load_migrations(self.directory)[0].sql, prepare=False)
        self.connection.execute(
            "INSERT INTO archive_storage_objects "
            "(endpoint, bucket, object_key, archive_key, size_bytes) "
            "VALUES ('https://example.test', 'bucket', 'key', 'key', 4)")
        self.assertEqual(migrate(self.connection, self.directory), [1])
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
            "VALUES (2, '0002-unknown.sql', repeat('0', 64))")
        with self.assertRaisesRegex(ValueError, "history differs"):
            migrate(self.connection, self.directory)

    def test_failed_upgrade_rolls_back_all_pending_changes(self):
        import psycopg
        migrate(self.connection, self.directory)
        (self.directory / "0002-add-note.sql").write_text(
            "ALTER TABLE archive_storage_objects ADD COLUMN note TEXT;")
        (self.directory / "0003-broken.sql").write_text(
            "SELECT * FROM missing_table;")
        with self.assertRaises(psycopg.Error):
            migrate(self.connection, self.directory)
        self.assertEqual(self.connection.execute(
            "SELECT version FROM archive_schema_migrations").fetchall(), [(1,)])
        self.assertEqual(self.connection.execute(
            "SELECT count(*) FROM information_schema.columns "
            "WHERE table_schema = current_schema() "
            "AND table_name = 'archive_storage_objects' AND column_name = 'note'"
        ).fetchone(), (0,))
        (self.directory / "0003-broken.sql").write_text("SELECT 1;")
        self.assertEqual(migrate(self.connection, self.directory), [2, 3])

    def test_repository_inventory_upgrade_and_observations(self):
        self.assertEqual(migrate(self.connection, self.directory), [1])
        for path in MIGRATION_DIRECTORY.glob("*.sql"):
            (self.directory / path.name).write_bytes(path.read_bytes())
        versions = [row.version for row in load_migrations(self.directory)]
        self.assertIn(2, versions)
        self.assertEqual(migrate(self.connection, self.directory), versions[1:])
        self.assertEqual(migrate(self.connection, self.directory), [])

        execute = self.connection.execute

        def scan(source, day):
            return execute(
                "INSERT INTO source_scans(source, observed_at) VALUES (%s, %s) RETURNING id",
                (source, day + "T00:00:00Z")).fetchone()[0]

        def reset(source, date, seen, populated):
            execute(
                "INSERT INTO discovered_resets VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (source, date, seen, seen, int(populated), 12 if populated else 0,
                 4294967295 if populated else None, 4294967295 if populated else None))

        def artifact(source, date, seen, **overrides):
            values = dict(source=source, reset_date=date,
                          object_key="ledgers/" + date + "/00000000--4294967295.xdr.zst",
                          relative_key="00000000--4294967295.xdr.zst",
                          first_ledger=4294967295, last_ledger=4294967295,
                          size_bytes=12, compression="zstd",
                          first_seen_scan=seen, last_seen_scan=seen)
            values.update(overrides)
            execute("INSERT INTO source_objects VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    tuple(values.values()))

        a = scan("source-a", "2025-01-01")
        b = scan("source-b", "2025-01-02")
        reset("source-a", "2024-01-01", a, True)
        reset("source-a", "2024-02-01", a, False)
        reset("source-b", "2024-01-01", b, True)
        artifact("source-a", "2024-01-01", a)
        artifact("source-b", "2024-01-01", b)

        import psycopg
        for args, overrides in [
            (("source-a", "2024-01-01", a), {}),
            (("source-a", "2024-03-01", a), {}),
            (("source-a", "2024-02-01", a), {"last_seen_scan": b}),
            (("source-a", "2024-02-01", a), {"size_bytes": 0}),
            (("source-a", "2024-02-01", a), {"last_ledger": 4294967296}),
            (("source-a", "2024-02-01", a), {"object_key": "wrong/reset/key"}),
            (("source-a", "2024-02-01", a), {"compression": "gzip"}),
        ]:
            with self.subTest(args=args, overrides=overrides):
                with self.assertRaises(psycopg.IntegrityError):
                    artifact(*args, **overrides)

        latest = scan("source-a", "2025-01-03")
        execute("UPDATE discovered_resets SET last_seen_scan = %s "
                "WHERE source = 'source-a' AND reset_date = '2024-02-01'", (latest,))
        self.assertEqual(execute(
            "SELECT source, listed_in_latest_scan FROM source_object_status ORDER BY source"
        ).fetchall(), [("source-a", False), ("source-b", True)])
        self.assertEqual(execute(
            "SELECT upstream_visible, batch_count FROM source_reset_status "
            "WHERE source = 'source-a' ORDER BY reset_date"
        ).fetchall(), [(False, 1), (True, 0)])
        self.assertEqual(execute(
            "SELECT first_seen_at < last_checked_at FROM source_reset_status "
            "WHERE source = 'source-a' ORDER BY reset_date"
        ).fetchall(), [(True,), (True,)])

    def test_import_job_and_batch_constraints(self):
        import psycopg

        for path in MIGRATION_DIRECTORY.glob("*.sql"):
            (self.directory / path.name).write_bytes(path.read_bytes())
        migrate(self.connection, self.directory)
        db = self.connection
        scan = db.execute(
            "INSERT INTO source_scans (source, observed_at) "
            "VALUES ('source-a', CURRENT_TIMESTAMP) RETURNING id").fetchone()[0]
        job = db.execute(
            "INSERT INTO import_jobs (scan_id, total_objects) VALUES (%s, 2) "
            "RETURNING id, state, next_object", (scan,)).fetchone()
        self.assertEqual(job[1:], ("queued", 0))
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            db.execute("INSERT INTO import_jobs (scan_id, total_objects) VALUES (0, 1)")
        insert = (
            "INSERT INTO import_batches "
            "(job_id, total_objects, batch_index, reset_date, object_key, "
            "first_ledger, last_ledger, size_bytes) "
            "VALUES (%s, %s, %s, '2026-01-01', %s, %s, %s, %s)")
        db.execute(insert, (job[0], 2, 0, "batch-a", 2, 10, 100))
        db.execute(insert, (job[0], 2, 1, "batch-b", 11, 20, 200))
        with self.assertRaises(psycopg.errors.UniqueViolation):
            db.execute(insert, (job[0], 2, 0, "batch-c", 21, 30, 100))
        with self.assertRaises(psycopg.errors.UniqueViolation):
            db.execute(insert, (job[0], 2, 1, "batch-a", 2, 10, 100))
        with self.assertRaises(psycopg.errors.CheckViolation):
            db.execute(insert, (job[0], 2, 2, "batch-c", 21, 30, 100))
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            db.execute(insert, (job[0], 3, 2, "batch-c", 21, 30, 100))
        other = db.execute(
            "INSERT INTO import_jobs (scan_id, total_objects) VALUES (%s, 1) "
            "RETURNING id", (scan,)).fetchone()[0]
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
