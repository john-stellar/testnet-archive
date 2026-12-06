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
        # Keep the synthetic upgrade/rollback fixtures independent of later
        # production migration numbers.
        for path in MIGRATION_DIRECTORY.glob("0001-*.sql"):
            (self.directory / path.name).write_bytes(path.read_bytes())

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

    def test_archival_objects_and_provenance_upgrade(self):
        import psycopg

        # Existing physical storage records must survive the forward migration.
        self.assertEqual(migrate(self.connection, self.directory), [1])
        self.connection.execute(
            "INSERT INTO archive_storage_objects "
            "(endpoint, bucket, object_key, archive_key, size_bytes) "
            "VALUES ('https://example.test', 'bucket', 'prefix/key', 'legacy/key', 7)")
        versions = [item.version for item in load_migrations()]
        self.assertEqual(migrate(self.connection), versions[1:])
        self.assertEqual(migrate(self.connection), [])
        self.assertEqual(self.connection.execute(
            "SELECT archive_key, size_bytes FROM archive_storage_objects"
        ).fetchall(), [("legacy/key", 7)])

        relative = "FFFFFFFF--0-15/FFFFFFFD--2-3.xdr.zst"
        digest, network = "a" * 64, "b" * 64
        first, second = "2026-08-14/" + relative, "2026-11-13/" + relative
        insert_object = (
            "INSERT INTO archival_objects "
            "(archive_key, reset_date, relative_key, first_ledger, last_ledger, "
            "artifact_sha256, size_bytes, network_id, compression) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
        )
        for key in (first, second):
            self.connection.execute(insert_object,
                (key, key[:10], relative, 2, 3, digest, 7, network, "zstd"))

        insert_provenance = (
            "INSERT INTO archive_object_provenance "
            "(manifest_sha256, archive_key, artifact_sha256, source_uri, "
            "captured_at, manifest_schema, verification_scope) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)"
        )
        def capture(manifest, key=first, artifact=digest):
            self.connection.execute(insert_provenance, (
                manifest, key, artifact,
                "s3://aws-public-blockchain/v1.1/stellar/ledgers/testnet/" + key,
                "2026-12-01T00:00:00Z", "stellar-testnet-backref-v1",
                "local byte integrity only; NOT consensus authenticity"))

        capture("c" * 64)
        capture("d" * 64)
        capture("e" * 64, second)
        self.assertEqual(self.connection.execute(
            "SELECT archive_key, count(*) FROM archive_object_provenance "
            "GROUP BY archive_key ORDER BY archive_key"
        ).fetchall(), [(first, 2), (second, 1)])
        with self.assertRaises(psycopg.errors.UniqueViolation):
            capture("c" * 64, second)
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            capture("f" * 64, first, "0" * 64)
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            capture("f" * 64, "missing/" + relative)
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            self.connection.execute("DELETE FROM archival_objects WHERE archive_key = %s", (first,))
        with self.assertRaises(psycopg.errors.UniqueViolation):
            self.connection.execute(insert_object,
                (first, first[:10], relative, 2, 3, "0" * 64, 7, network, "zstd"))
        for bad in (
            (first, "2026-09-01", relative, 2, 3, digest, 7, network, "zstd"),
            ("2026-09-01/" + relative, "2026-09-01", relative, 3, 2, digest, 7, network, "zstd"),
            ("2026-09-01/" + relative, "2026-09-01", relative, 2, 3, "bad", 7, network, "zstd"),
            ("2026-09-01/" + relative, "2026-09-01", relative, 2, 3, digest, 0, network, "zstd"),
        ):
            with self.subTest(bad=bad), self.assertRaises(psycopg.errors.CheckViolation):
                self.connection.execute(insert_object, bad)
        self.assertEqual(self.connection.execute(
            "SELECT count(*) FROM archival_objects").fetchone(), (2,))
        self.assertEqual(self.connection.execute(
            "SELECT count(*) FROM archive_object_provenance").fetchone(), (3,))
