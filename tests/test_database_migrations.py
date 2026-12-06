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
        operations = next(row for row in rows if row.name.endswith("-archive-operations.sql"))
        self.assertIn("CREATE TABLE archive_operations", operations.sql)
        self.assertIn("CREATE TABLE archive_operation_results", operations.sql)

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
        for path in MIGRATION_DIRECTORY.glob("*.sql"):
            (self.directory / path.name).write_bytes(path.read_bytes())
        self.versions = [row.version for row in load_migrations(self.directory)]
        self.next_version = self.versions[-1] + 1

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

    def insert_operation(self, *, reset="2026-08-14", sequence=2, transaction=0,
                         operation=0, digest=b"h" * 32, kind=1, payload=b"\x00" * 4):
        self.connection.execute(
            "INSERT INTO archive_operations "
            "(reset_date, ledger_sequence, transaction_index, operation_index, "
            "transaction_hash, operation_type, operation_xdr) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (reset, sequence, transaction, operation, digest, kind, payload))

    def insert_result(self, *, reset="2026-08-14", sequence=2, transaction=0,
                      operation=0, code=-1, payload=b"\x00" * 4):
        self.connection.execute(
            "INSERT INTO archive_operation_results "
            "(reset_date, ledger_sequence, transaction_index, operation_index, "
            "result_code, result_xdr) VALUES (%s, %s, %s, %s, %s, %s)",
            (reset, sequence, transaction, operation, code, payload))

    def test_operation_identity_and_optional_results(self):
        import psycopg
        migrate(self.connection, self.directory)
        self.insert_operation()
        self.insert_operation(operation=1)
        self.insert_operation(transaction=1)
        self.insert_operation(sequence=4294967295)
        self.insert_operation(reset="2026-10-01")
        self.insert_result()
        self.insert_result(operation=1, code=0)
        self.insert_result(reset="2026-10-01")
        with self.assertRaises(psycopg.errors.UniqueViolation):
            self.insert_operation()
        with self.assertRaises(psycopg.errors.UniqueViolation):
            self.insert_result()
        for kwargs in ({"sequence": 3}, {"transaction": 2}, {"operation": 2},
                       {"reset": "2026-12-01"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(psycopg.errors.ForeignKeyViolation):
                self.insert_result(**kwargs)
        rows = self.connection.execute(
            "SELECT o.ledger_sequence, o.transaction_index, o.operation_index, r.result_code "
            "FROM archive_operations o LEFT JOIN archive_operation_results r "
            "USING (reset_date, ledger_sequence, transaction_index, operation_index) "
            "WHERE o.reset_date = '2026-08-14' AND o.transaction_hash = %s "
            "ORDER BY o.ledger_sequence, o.transaction_index, o.operation_index",
            (b"h" * 32,)).fetchall()
        self.assertEqual(rows, [(2, 0, 0, -1), (2, 0, 1, 0), (2, 1, 0, None),
                                (4294967295, 0, 0, None)])
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            self.connection.execute(
                "DELETE FROM archive_operations WHERE reset_date = '2026-08-14' "
                "AND ledger_sequence = 2 AND transaction_index = 0 AND operation_index = 0")

    def test_operation_constraints_and_atomic_rollback(self):
        import psycopg
        migrate(self.connection, self.directory)
        for kwargs in ({"sequence": 1}, {"sequence": 4294967296}, {"transaction": -1},
                       {"operation": -1}, {"digest": b"x" * 31}, {"kind": -1},
                       {"payload": b""}, {"payload": b"abc"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(psycopg.errors.CheckViolation):
                self.insert_operation(**kwargs)
        with self.assertRaises(psycopg.errors.CheckViolation):
            with self.connection.transaction():
                self.insert_operation()
                self.insert_result(payload=b"")
        self.assertEqual(self.connection.execute(
            "SELECT count(*) FROM archive_operations").fetchone(), (0,))
        self.assertEqual(self.connection.execute(
            "SELECT count(*) FROM archive_operation_results").fetchone(), (0,))
        self.insert_operation()
        with self.assertRaises(psycopg.errors.CheckViolation):
            self.insert_result(payload=b"x")
