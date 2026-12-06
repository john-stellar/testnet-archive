"""Exercise asset identities and chronological indexes on PostgreSQL."""

import os
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from database_migrations import MIGRATION_DIRECTORY, load_migrations, migrate


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_MIGRATION_DSN"),
                     "PostgreSQL migration service not configured")
class AssetActivitySchemaTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql

        self.connection = psycopg.connect(
            os.environ["ARCHIVE_TEST_MIGRATION_DSN"], autocommit=True)
        self.addCleanup(self.connection.close)
        schema = sql.Identifier("asset_activity_" + uuid4().hex)
        self.connection.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.addCleanup(self.connection.execute,
                        sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        self.connection.execute(sql.SQL("SET search_path TO {}").format(schema))
        self.assertEqual(migrate(self.connection),
                         [item.version for item in load_migrations()])
        self.assertEqual(migrate(self.connection), [])

    def test_asset_identity_and_reset_history(self):
        import psycopg

        execute = self.connection.execute
        old, new = "2026-08-14", "2026-11-13"
        a, b = "a" * 64, "b" * 64
        usd = "credit:USD:" + a
        assets = ("native", "credit:XLM:" + a, usd, "credit:usd:" + a,
                  "credit:USD:" + b, "credit:A12345678901:" + a, "pool:" + a,
                  "contract:" + a, "contract:" + b)
        ledger = "INSERT INTO asset_ledger_activity VALUES (%s,%s,%s)"
        tx = "INSERT INTO asset_transaction_activity VALUES (%s,%s,%s,%s)"
        for asset in assets:
            execute(ledger, (new, 2, asset))
            execute(tx, (new, 2, 0, asset))
        execute(ledger, (old, 2, usd))
        execute(ledger, (new, 3, usd))
        for row in ((old, 2, 0, usd), (new, 3, 0, usd), (new, 3, 1, usd)):
            execute(tx, row)
        self.assertEqual(execute(
            "SELECT count(DISTINCT asset_key) FROM asset_ledger_activity "
            "WHERE reset_date = %s AND ledger_sequence = 2", (new,)
        ).fetchone(), (len(assets),))
        self.assertEqual(execute(
            "SELECT reset_date::text, ledger_sequence, transaction_index "
            "FROM asset_transaction_activity WHERE asset_key = %s "
            "ORDER BY reset_date DESC, ledger_sequence DESC, transaction_index DESC",
            (usd,)
        ).fetchall(), [(new, 3, 1), (new, 3, 0), (new, 2, 0), (old, 2, 0)])
        self.assertEqual(execute(
            "SELECT ledger_sequence, transaction_index FROM asset_transaction_activity "
            "WHERE asset_key = %s AND reset_date = %s "
            "AND (ledger_sequence, transaction_index) < (3, 1) "
            "ORDER BY ledger_sequence DESC, transaction_index DESC LIMIT 1",
            (usd, new)
        ).fetchall(), [(3, 0)])
        with self.assertRaises(psycopg.errors.UniqueViolation):
            execute(ledger, (new, 2, usd))
        with self.assertRaises(psycopg.errors.UniqueViolation):
            execute(tx, (new, 3, 1, usd))
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            execute(tx, (old, 2, 0, "native"))
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            execute("DELETE FROM asset_ledger_activity WHERE reset_date = %s "
                    "AND ledger_sequence = 2 AND asset_key = %s", (new, usd))

    def test_invalid_identity_and_position(self):
        import psycopg

        execute = self.connection.execute
        reset, issuer = "2026-11-13", "a" * 64
        ledger = "INSERT INTO asset_ledger_activity VALUES (%s,%s,%s)"
        tx = "INSERT INTO asset_transaction_activity VALUES (%s,%s,%s,%s)"
        for key in ("contract:", "contract:" + issuer[:-1],
                    "contract:" + issuer + "a", "contract:" + issuer.upper(),
                    "contract:" + "g" * 64, "contract:" + issuer + "\n",
                    "contract:USD:" + issuer, "XLM", "native:" + issuer, "credit::" + issuer,
                    "credit:ABCDEFGHIJKLM:" + issuer, "credit:US-D:" + issuer,
                    "credit:USD:" + issuer.upper(), "credit:USD:" + issuer[:-1],
                    "pool:" + issuer + "a", "pool:" + "g" * 64,
                    "native\n", "credit:USD:" + issuer + "\n"):
            with self.subTest(key=key), self.assertRaises(psycopg.errors.CheckViolation):
                execute(ledger, (reset, 2, key))
        for sequence in (1, 4294967296):
            with self.subTest(sequence=sequence), self.assertRaises(psycopg.errors.CheckViolation):
                execute(ledger, (reset, sequence, "native"))
        with self.assertRaises(psycopg.errors.NotNullViolation):
            execute(ledger, (reset, 2, None))
        execute(ledger, (reset, 4294967295, "native"))
        execute(tx, (reset, 4294967295, 4294967295, "native"))
        for position in (-1, 4294967296):
            with self.assertRaises(psycopg.errors.CheckViolation):
                execute(tx, (reset, 4294967295, position, "native"))

    def test_contract_asset_upgrade_preserves_existing_activity(self):
        import psycopg
        from psycopg import sql

        execute = self.connection.execute
        schema = sql.Identifier("asset_upgrade_" + uuid4().hex)
        execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.addCleanup(execute, sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        execute(sql.SQL("SET search_path TO {}").format(schema))
        migrations = load_migrations()
        extension = next(item for item in migrations
                         if item.name.endswith("-contract-associated-assets.sql"))
        with tempfile.TemporaryDirectory() as directory:
            for item in migrations:
                if item.version < extension.version:
                    (Path(directory) / item.name).write_bytes(
                        (MIGRATION_DIRECTORY / item.name).read_bytes())
            self.assertEqual(migrate(self.connection, directory),
                             list(range(1, extension.version)))

        reset, digest = "2026-11-13", "a" * 64
        keys = ("native", "credit:XLM:" + digest, "pool:" + digest)
        contract = "contract:" + digest
        ledger = "INSERT INTO asset_ledger_activity VALUES (%s,%s,%s)"
        tx = "INSERT INTO asset_transaction_activity VALUES (%s,%s,%s,%s)"
        for key in keys:
            execute(ledger, (reset, 2, key))
            execute(tx, (reset, 2, 0, key))
        with self.assertRaises(psycopg.errors.CheckViolation):
            execute(ledger, (reset, 2, contract))

        self.assertEqual(migrate(self.connection),
                         [item.version for item in migrations
                          if item.version >= extension.version])
        self.assertEqual(migrate(self.connection), [])
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            execute(tx, (reset, 2, 0, contract))
        execute(ledger, (reset, 2, contract))
        execute(tx, (reset, 2, 0, contract))
        self.assertEqual({row[0] for row in execute(
            "SELECT asset_key FROM asset_transaction_activity"
        ).fetchall()}, set(keys) | {contract})
        with self.assertRaises(psycopg.errors.UniqueViolation):
            execute(tx, (reset, 2, 0, contract))
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            execute("DELETE FROM asset_ledger_activity WHERE asset_key = %s",
                    (contract,))

    def test_index_definitions(self):
        rows = dict(self.connection.execute(
            "SELECT indexname, indexdef FROM pg_indexes "
            "WHERE schemaname = current_schema() "
            "AND tablename IN ('asset_ledger_activity', 'asset_transaction_activity')"
        ).fetchall())
        for name, columns in (
            ("asset_ledger_activity_history_idx",
             "(asset_key, reset_date DESC, ledger_sequence DESC)"),
            ("asset_transaction_activity_history_idx",
             "(asset_key, reset_date DESC, ledger_sequence DESC, transaction_index DESC)"),
            ("asset_transaction_activity_ledger_idx",
             "(reset_date, ledger_sequence, asset_key)"),
        ):
            with self.subTest(index=name):
                self.assertIn("USING btree " + columns, rows[name])
