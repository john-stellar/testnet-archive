"""Exercise reset-qualified ledger-entry change storage on PostgreSQL."""

import hashlib
import os
from pathlib import Path
import sys
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from database_migrations import migrate, load_migrations


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_MIGRATION_DSN"),
                     "PostgreSQL migration service not configured")
class LedgerEntryChangeSchemaTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql

        self.connection = psycopg.connect(
            os.environ["ARCHIVE_TEST_MIGRATION_DSN"], autocommit=True)
        self.addCleanup(self.connection.close)
        schema = sql.Identifier("changes_" + uuid4().hex)
        self.connection.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.addCleanup(self.connection.execute,
                        sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        self.connection.execute(sql.SQL("SET search_path TO {}").format(schema))
        self.assertEqual(migrate(self.connection),
                         [row.version for row in load_migrations()])
        self.assertEqual(migrate(self.connection), [])
        # LedgerKey::ACCOUNT, PublicKey::ED25519, 32-byte key.
        self.key = bytes(8) + bytes(range(32))
        self.other_key = bytes(8) + bytes(reversed(range(32)))
        self.removed = bytes.fromhex("00000002") + self.key

    def stream(self, reset="2026-01-01", ledger=2, index=0,
               scope="operation", transaction=0, operation=0, upgrade=None):
        self.connection.execute(
            "INSERT INTO ledger_entry_change_streams VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (reset, ledger, index, scope, transaction, operation, upgrade))

    def change(self, reset="2026-01-01", ledger=2, stream=0, index=0,
               kind=2, key=None, payload=None):
        self.connection.execute(
            "INSERT INTO ledger_entry_changes "
            "(reset_date,ledger_sequence,stream_index,change_index,change_type,"
            "ledger_key_xdr,change_xdr) VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (reset, ledger, stream, index, kind,
             self.key if key is None else key,
             self.removed if payload is None else payload))

    def test_order_and_reset_isolation(self):
        self.stream()
        self.stream(index=1, scope="upgrade", transaction=None, operation=None,
                    upgrade=0)
        self.stream(reset="2026-02-01")
        self.change(index=0)
        self.change(index=1)
        self.change(stream=1)
        self.change(reset="2026-02-01")
        rows = self.connection.execute(
            "SELECT stream_index,change_index,change_xdr FROM ledger_entry_changes "
            "WHERE reset_date=%s AND ledger_key_sha256=%s AND ledger_key_xdr=%s "
            "ORDER BY ledger_sequence,stream_index,change_index",
            ("2026-01-01", hashlib.sha256(self.key).digest(), self.key)).fetchall()
        self.assertEqual(rows, [(0, 0, self.removed), (0, 1, self.removed),
                                (1, 0, self.removed)])
        self.assertEqual(self.connection.execute(
            "SELECT count(*) FROM ledger_entry_changes").fetchone(), (4,))

    def test_all_change_discriminants(self):
        self.stream()
        for kind in range(5):
            # Deliberately minimal structural fixtures, not decoded LedgerEntries.
            # Full XDR validation belongs to ingestion.
            payload = kind.to_bytes(4, "big") + self.key
            self.change(index=kind, kind=kind, payload=payload)
        self.assertEqual(self.connection.execute(
            "SELECT change_type FROM ledger_entry_changes ORDER BY change_index"
        ).fetchall(), [(0,), (1,), (2,), (3,), (4,)])

    def test_reject_invalid_and_duplicate_streams(self):
        import psycopg

        self.stream()
        for overrides in (
            {"index": 1},  # duplicate semantic source vector
            {"index": 1, "scope": "upgrade", "upgrade": 0},
            {"index": 1, "operation": None},
            {"index": 1, "transaction": -1},
            {"index": 1, "ledger": 1},
            {"index": 1, "ledger": 4294967296},
            {"index": 1, "scope": "fee_processing"},
            {"index": 1, "scope": "unknown"},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(psycopg.IntegrityError):
                self.stream(**overrides)
        self.stream(index=1, scope="fee_processing", operation=None)
        self.stream(index=2, scope="transaction_before", operation=None)
        self.stream(index=3, scope="transaction_after", operation=None)
        self.stream(index=4, scope="post_transaction_fee_processing", operation=None)

    def test_reject_orphans_invalid_payloads_and_duplicate_positions(self):
        import psycopg

        self.stream()
        self.change()
        for overrides in (
            {}, {"index": -1}, {"index": 4294967296},
            {"index": 1, "stream": 9}, {"index": 1, "reset": "2026-02-01"},
            {"index": 1, "key": b""}, {"index": 1, "key": b"abc"},
            {"index": 1, "kind": 5}, {"index": 1, "kind": 1},
            {"index": 1, "payload": b""}, {"index": 1, "payload": self.removed + b"x"},
            {"index": 1, "key": self.other_key},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(psycopg.IntegrityError):
                self.change(**overrides)
        with self.assertRaises(psycopg.IntegrityError):
            self.connection.execute("DELETE FROM ledger_entry_change_streams")
        self.assertEqual(self.connection.execute(
            "SELECT count(*) FROM ledger_entry_changes").fetchone(), (1,))
