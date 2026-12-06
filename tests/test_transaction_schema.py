"""Verify the transaction envelope and result schema on real PostgreSQL."""

from datetime import date
import os
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from database_migrations import MIGRATION_DIRECTORY, load_migrations, migrate

RESET = date(2025, 6, 18)
OTHER = date(2025, 8, 14)
HASH = bytes(range(32))
# Synthetic aligned opaque payloads: SQL does not validate XDR semantics.
ENVELOPE = bytes.fromhex("0000000200000001")
RESULT = bytes.fromhex("0000000000000000ffffffff00000000")


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_MIGRATION_DSN"),
                     "PostgreSQL migration service not configured")
class TransactionSchemaTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        self.db = psycopg.connect(os.environ["ARCHIVE_TEST_MIGRATION_DSN"],
                                  autocommit=True)
        self.addCleanup(self.db.close)
        schema = sql.Identifier("transactions_" + uuid4().hex)
        self.db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.addCleanup(self.db.execute, sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        self.db.execute(sql.SQL("SET search_path TO {}").format(schema))
        self.assertEqual(migrate(self.db), [m.version for m in load_migrations()])
        self.assertEqual(migrate(self.db), [])

    def envelope(self, reset=RESET, ledger=2, index=0, tx_hash=HASH, payload=ENVELOPE):
        self.db.execute(
            "INSERT INTO transaction_envelopes "
            "(reset_date, ledger_sequence, transaction_index, transaction_hash, envelope_xdr) "
            "VALUES (%s, %s, %s, %s, %s)", (reset, ledger, index, tx_hash, payload))

    def result(self, reset=RESET, ledger=2, index=0, payload=RESULT):
        self.db.execute(
            "INSERT INTO transaction_results "
            "(reset_date, ledger_sequence, transaction_index, result_xdr) "
            "VALUES (%s, %s, %s, %s)", (reset, ledger, index, payload))

    def test_round_trip_and_reset_qualified_identity(self):
        for reset in (RESET, OTHER):
            self.envelope(reset)
            self.result(reset)
        self.envelope(index=1, tx_hash=b"x" * 32)
        self.result(index=1)
        self.envelope(ledger=4294967295)
        self.result(ledger=4294967295)
        rows = self.db.execute(
            "SELECT e.reset_date, e.ledger_sequence, e.transaction_index, "
            "e.envelope_xdr, r.result_xdr FROM transaction_envelopes e "
            "JOIN transaction_results r USING (reset_date, ledger_sequence, transaction_index) "
            "WHERE e.transaction_hash = %s ORDER BY e.reset_date, e.ledger_sequence", (HASH,)
        ).fetchall()
        self.assertEqual(rows, [(RESET, 2, 0, ENVELOPE, RESULT),
                                (RESET, 4294967295, 0, ENVELOPE, RESULT),
                                (OTHER, 2, 0, ENVELOPE, RESULT)])

    def test_reject_duplicate_and_unmatched_results(self):
        import psycopg
        self.envelope()
        self.result()
        with self.assertRaises(psycopg.errors.UniqueViolation):
            self.envelope(tx_hash=b"y" * 32)
        with self.assertRaises(psycopg.errors.UniqueViolation):
            self.envelope(index=1)
        with self.assertRaises(psycopg.errors.UniqueViolation):
            self.result()
        for identity in ((OTHER, 2, 0), (RESET, 3, 0), (RESET, 2, 1)):
            with self.subTest(identity=identity), self.assertRaises(psycopg.errors.ForeignKeyViolation):
                self.result(*identity)
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            self.db.execute("DELETE FROM transaction_envelopes")

    def test_reject_invalid_identity_and_payloads(self):
        import psycopg
        for kwargs in ({"ledger": 1}, {"ledger": 4294967296}, {"index": -1},
                       {"index": 4294967296}, {"tx_hash": b"x" * 31},
                       {"payload": b""}, {"payload": b"12345"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(psycopg.errors.CheckViolation):
                self.envelope(**kwargs)
        self.envelope()
        for payload in (b"", b"12345"):
            with self.assertRaises(psycopg.errors.CheckViolation):
                self.result(payload=payload)

    def test_atomic_envelope_and_result(self):
        import psycopg
        with self.assertRaises(psycopg.errors.CheckViolation):
            with self.db.transaction():
                self.envelope()
                self.result(payload=b"")
        self.assertEqual(self.db.execute("SELECT count(*) FROM transaction_envelopes").fetchone(), (0,))
        self.assertEqual(self.db.execute("SELECT count(*) FROM transaction_results").fetchone(), (0,))

    def test_upgrade_keeps_storage_rows(self):
        # Apply the migration prefix in an independent empty schema.
        from psycopg import sql
        schema = sql.Identifier("upgrade_" + uuid4().hex)
        self.db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.addCleanup(self.db.execute, sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        self.db.execute(sql.SQL("SET search_path TO {}").format(schema))
        migrations = load_migrations()
        target = next(m for m in migrations if m.name.endswith("-transaction-envelopes-and-results.sql"))
        with tempfile.TemporaryDirectory() as directory:
            for m in migrations[:target.version - 1]:
                (Path(directory) / m.name).write_bytes((MIGRATION_DIRECTORY / m.name).read_bytes())
            migrate(self.db, directory)
            self.db.execute(
                "INSERT INTO archive_storage_objects "
                "(endpoint, bucket, object_key, archive_key, size_bytes) "
                "VALUES ('https://example.test', 'bucket', 'key', 'key', 7)")
            self.assertEqual(migrate(self.db), [m.version for m in migrations[target.version - 1:]])
            self.assertEqual(self.db.execute("SELECT size_bytes FROM archive_storage_objects").fetchone(), (7,))
            self.envelope()
            self.result()
