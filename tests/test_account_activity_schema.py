"""Exercise reset-qualified account history indexes on PostgreSQL."""

import os
from pathlib import Path
import sys
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from database_migrations import load_migrations, migrate


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_MIGRATION_DSN"),
                     "PostgreSQL migration service not configured")
class AccountActivitySchemaTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql

        self.connection = psycopg.connect(
            os.environ["ARCHIVE_TEST_MIGRATION_DSN"], autocommit=True)
        self.addCleanup(self.connection.close)
        schema = sql.Identifier("activity_" + uuid4().hex)
        self.connection.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.addCleanup(self.connection.execute,
                        sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        self.connection.execute(sql.SQL("SET search_path TO {}").format(schema))
        self.assertEqual(migrate(self.connection),
                         [item.version for item in load_migrations()])
        self.assertEqual(migrate(self.connection), [])

    def test_history_is_reset_qualified_and_deduplicated(self):
        import psycopg

        execute = self.connection.execute
        account, other = bytes(32), bytes([1]) * 32
        old, new = "2026-08-14", "2026-11-13"
        ledger = "INSERT INTO account_ledger_activity VALUES (%s,%s,%s)"
        tx = "INSERT INTO account_transaction_activity VALUES (%s,%s,%s,%s)"
        for row in ((old, 2, account), (new, 2, account),
                    (new, 3, account), (new, 3, other)):
            execute(ledger, row)
        for row in ((old, 2, 0, account), (new, 2, 0, account),
                    (new, 3, 0, account), (new, 3, 1, account),
                    (new, 3, 1, other)):
            execute(tx, row)
        self.assertEqual(execute(
            "SELECT ledger_sequence FROM account_ledger_activity "
            "WHERE account_id = %s AND reset_date = %s "
            "ORDER BY ledger_sequence DESC", (account, new)
        ).fetchall(), [(3,), (2,)])
        self.assertEqual(execute(
            "SELECT reset_date::text, ledger_sequence, transaction_index "
            "FROM account_transaction_activity WHERE account_id = %s "
            "ORDER BY reset_date DESC, ledger_sequence DESC, transaction_index DESC",
            (account,)
        ).fetchall(), [(new, 3, 1), (new, 3, 0), (new, 2, 0), (old, 2, 0)])
        with self.assertRaises(psycopg.errors.UniqueViolation):
            execute(ledger, (new, 3, account))
        with self.assertRaises(psycopg.errors.UniqueViolation):
            execute(tx, (new, 3, 1, account))
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            execute(tx, (old, 3, 0, account))
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            execute(tx, (old, 2, 0, other))
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            execute("DELETE FROM account_ledger_activity WHERE reset_date = %s "
                    "AND ledger_sequence = %s AND account_id = %s", (new, 3, account))
        for row in ((new, 1, account), (new, 4294967296, account),
                    (new, 4, bytes(31)), (new, 4, bytes(33))):
            with self.subTest(row=row), self.assertRaises(psycopg.errors.CheckViolation):
                execute(ledger, row)
        for position in (-1, 4294967296):
            with self.assertRaises(psycopg.errors.CheckViolation):
                execute(tx, (new, 3, position, account))

    def test_lookup_indexes(self):
        rows = dict(self.connection.execute(
            "SELECT indexname, indexdef FROM pg_indexes "
            "WHERE schemaname = current_schema() "
            "AND tablename IN ('account_ledger_activity', 'account_transaction_activity')"
        ).fetchall())
        for name, columns in (
            ("account_ledger_activity_history_idx",
             "(account_id, reset_date DESC, ledger_sequence DESC)"),
            ("account_transaction_activity_history_idx",
             "(account_id, reset_date DESC, ledger_sequence DESC, transaction_index DESC)"),
            ("account_transaction_activity_ledger_idx",
             "(reset_date, ledger_sequence, account_id)"),
        ):
            with self.subTest(index=name):
                self.assertIn("USING btree " + columns, rows[name])

    def test_muxed_account_ids_are_exact_and_reset_qualified(self):
        from decimal import Decimal
        import psycopg

        execute = self.connection.execute
        key = bytes(32)
        maximum = 2**64 - 1
        old, new = "2026-08-14", "2026-11-13"
        ledger = "INSERT INTO muxed_account_ledger_activity VALUES (%s,%s,%s,%s)"
        tx = "INSERT INTO muxed_account_transaction_activity VALUES (%s,%s,%s,%s,%s)"
        for reset in (old, new):
            execute("INSERT INTO account_ledger_activity VALUES (%s,%s,%s)", (reset, 2, key))
            execute("INSERT INTO account_transaction_activity VALUES (%s,%s,%s,%s)",
                    (reset, 2, 0, key))
            for muxed_id in (0, maximum):
                execute(ledger, (reset, 2, key, muxed_id))
                execute(tx, (reset, 2, 0, key, muxed_id))
        self.assertEqual(execute(
            "SELECT muxed_id FROM muxed_account_transaction_activity WHERE reset_date = %s "
            "ORDER BY muxed_id", (new,)).fetchall(), [(Decimal(0),), (Decimal(maximum),)])
        for invalid in (-1, maximum + 1, Decimal("1.5"), Decimal("NaN")):
            with self.subTest(invalid=invalid), self.assertRaises(psycopg.errors.CheckViolation):
                execute(ledger, (new, 2, key, invalid))
        with self.assertRaises(psycopg.errors.UniqueViolation):
            execute(ledger, (old, 2, key, maximum))
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            execute(ledger, (old, 3, key, 0))
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            execute(tx, (old, 2, 0, key, 1))
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            execute(tx, (old, 2, 1, key, 0))
