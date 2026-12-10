"""Exercise reset-qualified contract history indexes on PostgreSQL."""

import os
from pathlib import Path
import sys
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from database_migrations import load_migrations, migrate


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_MIGRATION_DSN"),
                     "PostgreSQL migration service not configured")
class ContractActivitySchemaTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql

        self.connection = psycopg.connect(
            os.environ["ARCHIVE_TEST_MIGRATION_DSN"], autocommit=True)
        self.addCleanup(self.connection.close)
        schema = sql.Identifier("contract_activity_" + uuid4().hex)
        self.connection.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.addCleanup(self.connection.execute,
                        sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        self.connection.execute(sql.SQL("SET search_path TO {}").format(schema))
        self.assertEqual(migrate(self.connection),
                         [item.version for item in load_migrations()])
        self.assertEqual(migrate(self.connection), [])

    def test_history_reset_isolation_and_pagination(self):
        import psycopg

        execute = self.connection.execute
        contract, other = bytes(32), bytes([255]) * 32
        old, new = "2026-08-14", "2026-11-13"
        ledger = "INSERT INTO contract_ledger_activity VALUES (%s,%s,%s)"
        tx = "INSERT INTO contract_transaction_activity VALUES (%s,%s,%s,%s)"
        for row in ((old, 2, contract), (new, 2, contract),
                    (new, 3, contract), (new, 3, other), (new, 4, contract)):
            execute(ledger, row)
        for row in ((old, 2, 0, contract), (new, 2, 0, contract),
                    (new, 3, 0, contract), (new, 3, 1, contract),
                    (new, 3, 1, other)):
            execute(tx, row)

        self.assertEqual(execute(
            "SELECT ledger_sequence FROM contract_ledger_activity "
            "WHERE contract_id = %s AND reset_date = %s "
            "ORDER BY ledger_sequence DESC", (contract, new)
        ).fetchall(), [(4,), (3,), (2,)])
        self.assertEqual(execute(
            "SELECT reset_date::text, ledger_sequence, transaction_index "
            "FROM contract_transaction_activity WHERE contract_id = %s "
            "ORDER BY reset_date DESC, ledger_sequence DESC, transaction_index DESC",
            (contract,)
        ).fetchall(), [(new, 3, 1), (new, 3, 0), (new, 2, 0), (old, 2, 0)])
        self.assertEqual(execute(
            "SELECT ledger_sequence, transaction_index FROM contract_transaction_activity "
            "WHERE contract_id = %s AND reset_date = %s "
            "AND (ledger_sequence, transaction_index) < (3, 1) "
            "ORDER BY ledger_sequence DESC, transaction_index DESC LIMIT 1",
            (contract, new)
        ).fetchall(), [(3, 0)])
        self.assertEqual(execute(
            "SELECT contract_id FROM contract_transaction_activity "
            "WHERE reset_date = %s AND ledger_sequence = 3 AND transaction_index = 1 "
            "ORDER BY contract_id", (new,)
        ).fetchall(), [(contract,), (other,)])
        with self.assertRaises(psycopg.errors.UniqueViolation):
            execute(ledger, (new, 3, contract))
        with self.assertRaises(psycopg.errors.UniqueViolation):
            execute(tx, (new, 3, 1, contract))
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            execute(tx, (old, 3, 0, contract))
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            execute(tx, (old, 2, 0, other))
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            execute("DELETE FROM contract_ledger_activity WHERE reset_date = %s "
                    "AND ledger_sequence = 3 AND contract_id = %s", (new, contract))

    def test_identifier_and_position_bounds(self):
        import psycopg

        execute = self.connection.execute
        reset, contract = "2026-11-13", bytes(32)
        ledger = "INSERT INTO contract_ledger_activity VALUES (%s,%s,%s)"
        tx = "INSERT INTO contract_transaction_activity VALUES (%s,%s,%s,%s)"
        for row in ((reset, 1, contract), (reset, 4294967296, contract),
                    (reset, 2, b""), (reset, 2, bytes(31)), (reset, 2, bytes(33)),
                    ("infinity", 2, contract), ("-infinity", 2, contract)):
            with self.subTest(row=row), self.assertRaises(psycopg.errors.CheckViolation):
                execute(ledger, row)
        with self.assertRaises(psycopg.errors.NotNullViolation):
            execute(ledger, (reset, 2, None))
        execute(ledger, (reset, 4294967295, contract))
        execute(tx, (reset, 4294967295, 4294967295, contract))
        for position in (-1, 4294967296):
            with self.assertRaises(psycopg.errors.CheckViolation):
                execute(tx, (reset, 4294967295, position, contract))

    def test_index_definitions(self):
        rows = dict(self.connection.execute(
            "SELECT indexname, indexdef FROM pg_indexes "
            "WHERE schemaname = current_schema() "
            "AND tablename IN ('contract_ledger_activity', 'contract_transaction_activity')"
        ).fetchall())
        for name, columns in (
            ("contract_ledger_activity_history_idx",
             "(contract_id, reset_date DESC, ledger_sequence DESC)"),
            ("contract_transaction_activity_history_idx",
             "(contract_id, reset_date DESC, ledger_sequence DESC, transaction_index DESC)"),
            ("contract_transaction_activity_ledger_idx",
             "(reset_date, ledger_sequence, contract_id)"),
        ):
            with self.subTest(index=name):
                self.assertIn("USING btree " + columns, rows[name])
