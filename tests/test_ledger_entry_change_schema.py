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

    def test_attempts_and_effective_changes_are_independent(self):
        import struct
        from ledger_effects import read_effective_changes, read_operation_attempts

        reset = "2026-01-01"
        other_reset = "2026-02-01"

        def transaction(index, code, day=reset):
            digest = bytes([index + 1]) * 32
            self.connection.execute(
                "INSERT INTO transaction_envelopes VALUES (%s,2,%s,%s,%s)",
                (day, index, digest, bytes(4)))
            if code is not None:
                # Structural result fixtures: feeCharged, discriminator, arm, ext.
                if code in (1, -13):
                    inner_code = 0 if code == 1 else -1
                    arm = digest + struct.pack(">qiII", 100, inner_code, 0, 0)
                else:
                    arm = bytes(4) if code in (0, -1) else b""
                result = struct.pack(">qi", 200, code) + arm + bytes(4)
                self.connection.execute(
                    "INSERT INTO transaction_results VALUES (%s,2,%s,%s)",
                    (day, index, result))
            return digest

        def operation(index, position, digest, day=reset, result=False):
            self.connection.execute(
                "INSERT INTO archive_operations VALUES (%s,2,%s,%s,%s,1,%s)",
                (day, index, position, digest, bytes(4)))
            if result:
                self.connection.execute(
                    "INSERT INTO archive_operation_results VALUES (%s,2,%s,%s,0,%s)",
                    (day, index, position, bytes(4)))

        for index, code in enumerate((0, -1, None, 1, -13, -5)):
            digest = transaction(index, code)
            operation(index, 0, digest, result=index in (0, 1, 3, 4))
            if index == 0:
                operation(index, 1, digest)
        operation(1, 1, bytes([2]) * 32)
        operation(0, 0, transaction(0, -1, other_reset), day=other_reset)

        for index in range(6):
            self.stream(index=index, transaction=index)
            self.change(stream=index)
        # A state observation is not a mutation; restored entries are.
        self.change(stream=0, index=1, kind=3,
                    payload=bytes.fromhex("00000003") + self.key)
        self.change(stream=0, index=2, kind=4,
                    payload=bytes.fromhex("00000004") + self.key)
        # Failed transactions can still produce fee or sequence effects.
        self.stream(index=6, scope="fee_processing", transaction=1, operation=None)
        self.change(stream=6)
        self.stream(index=7, scope="transaction_before", transaction=1, operation=None)
        self.change(stream=7)
        self.stream(index=8, scope="post_transaction_fee_processing",
                    transaction=4, operation=None)
        self.change(stream=8)
        self.stream(index=9, scope="upgrade", transaction=None, operation=None,
                    upgrade=0)
        self.change(stream=9)
        self.stream(reset=other_reset)
        self.change(reset=other_reset)

        attempts = read_operation_attempts(self.connection, reset, 2)
        self.assertEqual(
            [(a.transaction_index, a.operation_index, a.transaction_succeeded,
              a.result_code) for a in attempts],
            [(0, 0, True, 0), (0, 1, True, None),
             (1, 0, False, 0), (1, 1, False, None), (2, 0, None, None),
             (3, 0, True, 0), (4, 0, False, 0), (5, 0, False, None)])
        self.assertEqual(attempts[2].result_xdr, bytes(4))
        self.assertEqual(attempts[2].operation_xdr, bytes(4))
        self.assertEqual(attempts[2].transaction_hash, bytes([2]) * 32)
        effects = read_effective_changes(self.connection, reset, 2)
        self.assertEqual([(c.stream_index, c.change_index, c.change_type) for c in effects],
                         [(0, 0, 2), (0, 2, 4), (3, 0, 2), (6, 0, 2),
                          (7, 0, 2), (8, 0, 2), (9, 0, 2)])
        self.assertEqual([c.scope for c in effects[-4:]],
                         ["fee_processing", "transaction_before",
                          "post_transaction_fee_processing", "upgrade"])
        self.assertEqual(effects[0].change_xdr, self.removed)
        self.assertEqual(effects[0].ledger_key_xdr, self.key)
        self.assertEqual(len(read_operation_attempts(self.connection, other_reset, 2)), 1)
        self.assertEqual(read_effective_changes(self.connection, other_reset, 2), ())
        self.assertEqual(read_operation_attempts(self.connection, reset, 3), ())
        self.assertEqual(read_effective_changes(self.connection, reset, 3), ())

    def test_short_or_missing_transaction_result_is_not_success(self):
        from ledger_effects import read_effective_changes, read_operation_attempts

        reset = "2026-01-01"
        self.connection.execute(
            "INSERT INTO transaction_envelopes VALUES (%s,2,0,%s,%s)",
            (reset, bytes(32), bytes(4)))
        self.connection.execute(
            "INSERT INTO archive_operations VALUES (%s,2,0,0,%s,1,%s)",
            (reset, bytes(32), bytes(4)))
        self.stream()
        self.change()
        for result in (None, bytes(4), bytes(12)):
            with self.subTest(result=result):
                if result is not None:
                    self.connection.execute(
                        "INSERT INTO transaction_results VALUES (%s,2,0,%s) "
                        "ON CONFLICT (reset_date,ledger_sequence,transaction_index) "
                        "DO UPDATE SET result_xdr=EXCLUDED.result_xdr", (reset, result))
                self.assertIsNone(
                    read_operation_attempts(self.connection, reset, 2)[0].transaction_succeeded)
                self.assertEqual(read_effective_changes(self.connection, reset, 2), ())
