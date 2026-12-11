"""Replay real serialized contract data and TTL changes at historical closes."""

from hashlib import sha256
import sqlite3
import struct
import unittest
from unittest.mock import Mock

from stellar_sdk import StrKey, xdr

from tests.contract.test_storage import storage_change
from tests.contract.test_deployments import KEY
from tests.ledger.test_changes import transaction_meta, changes
from tests.ledger.test_order import ordered_fixture
from tests.test_event_order import words
from contract_state import read_contract_state, reconstruct_contract_state
from historical_fields import FieldState


CONTRACT = StrKey.encode_contract(KEY)
DATA_KEY = words(6, 1) + KEY + words(3, 99, 1)
TTL_KEY = words(9) + sha256(DATA_KEY).digest()


def ttl_change(kind, live_until=3):
    if kind == 2:
        return words(kind) + TTL_KEY
    return words(kind, 2) + TTL_KEY + words(live_until, 0)


def ledger(sequence, previous, mutations=(), *, success=True, version=2):
    meta, _, _ = ordered_fixture(sequence=sequence, version=version)
    arm = getattr(meta, f"v{version}")
    header = arm.ledger_header.header
    header.ledger_version = xdr.Uint32(23)
    header.previous_ledger_hash = xdr.Hash(previous)
    arm.ledger_header.hash = xdr.Hash(sha256(header.to_xdr_bytes()).digest())
    tx = arm.tx_processing[0]
    tx.tx_apply_processing = transaction_meta(4, [], [list(mutations)], [])
    if success:
        tx.result.result = xdr.TransactionResult.from_xdr_bytes(
            struct.pack(">qiII", 100, 0, 0, 0))
    return xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())


def digest(meta):
    return getattr(meta, f"v{meta.v}").ledger_header.hash.hash


class ContractStateTest(unittest.TestCase):
    def replay(self, records, first=2, last=4):
        return reconstruct_contract_state(records, "2026-08-14", CONTRACT, first, last)

    def test_replay_exact_keys_ttl_and_expiration(self):
        first = ledger(2, bytes(32), [
            ttl_change(0), storage_change(0, durability=1),
            storage_change(0, durability=0), storage_change(0, owner=bytes(32))])
        second = ledger(3, digest(first), [
            storage_change(3, durability=1), storage_change(1, durability=1, value=456),
            storage_change(2, durability=0)])
        third = ledger(4, digest(second), [
            storage_change(1, durability=1, value=999), ttl_change(1, 20)], success=False)
        state = self.replay([first, second, third]).value
        self.assertTrue(state.complete_history)
        self.assertTrue(state.live_state_complete)
        self.assertEqual(len(state.entries), 1)
        entry = state.entries[0]
        self.assertEqual(entry.key_xdr, DATA_KEY)
        self.assertEqual(entry.last_recorded_ledger, 3)
        self.assertEqual(entry.entry_xdr, storage_change(1, durability=1, value=456)[4:])
        self.assertEqual(entry.live_until_ledger, 3)
        self.assertEqual(entry.liveness, "expired")
        self.assertEqual(self.replay([first, second], last=3).value.entries[0].liveness, "live")

    def test_restore_eviction_and_unknown_ttl(self):
        first = ledger(2, bytes(32), [storage_change(0, durability=1)])
        self.assertFalse(self.replay([first], last=2).value.live_state_complete)
        second = ledger(3, digest(first), [storage_change(4, durability=1), ttl_change(4, 8)])
        self.assertEqual(self.replay([first, second], last=3).value.entries[0].live_until_ledger, 8)
        third = ledger(4, digest(second))
        third.v2.evicted_keys = [xdr.LedgerKey.from_xdr_bytes(DATA_KEY)]
        self.assertEqual(self.replay([first, second, third]).value.entries, ())

    def test_gaps_partial_history_and_mismatched_chain(self):
        first = ledger(2, bytes(32))
        third = ledger(4, bytes(32), [storage_change(1, durability=1)])
        self.assertIs(self.replay([first, third]).state, FieldState.UNAVAILABLE)
        self.assertIs(self.replay([first]).state, FieldState.UNAVAILABLE)
        state = self.replay([third], first=4).value
        self.assertFalse(state.complete_history)
        self.assertEqual(state.entries[0].liveness, "unknown")
        with self.assertRaisesRegex(ValueError, "previous-ledger hash"):
            self.replay([first, ledger(3, bytes(32))], last=3)
        self.assertIs(self.replay([ledger(2, bytes(32), version=0)], last=2).state,
                      FieldState.UNSUPPORTED)

    def test_reset_qualified_read_and_validation(self):
        first = ledger(2, bytes(32))
        db = Mock()
        db.execute.return_value = [(2, first.to_xdr_bytes(), 23)]
        self.assertEqual(read_contract_state(db, "2026-08-14", CONTRACT, 2).value.entries, ())
        db.execute.assert_called_once_with(
            "SELECT sequence, close_meta, protocol_version FROM ingested_ledgers "
            "WHERE reset_date = %s AND sequence BETWEEN %s AND %s ORDER BY sequence",
            ("2026-08-14", 2, 2))
        db.execute.return_value = []
        self.assertIs(read_contract_state(db, "2026-11-13", CONTRACT, 2).state, FieldState.UNAVAILABLE)
        db.execute.return_value = [(2, first.to_xdr_bytes(), 24)]
        with self.assertRaisesRegex(ValueError, "protocol version"):
            read_contract_state(db, "2026-08-14", CONTRACT, 2)

    def test_adaptive_replay_expands_after_backfill(self):
        reset = "2026-08-14"
        other = "2026-11-13"
        first = ledger(2, bytes(32), [storage_change(0, durability=1), ttl_change(0, 8)])
        second = ledger(3, digest(first))
        third = ledger(4, digest(second), [storage_change(1, durability=1, value=456)])
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE ingested_ledgers (reset_date TEXT, sequence INTEGER, "
                   "close_meta BLOB, protocol_version INTEGER, PRIMARY KEY (reset_date, sequence))")
        connection = Mock()
        connection.execute.side_effect = lambda sql, params: db.execute(sql.replace("%s", "?"), params)

        def insert(reset_date, sequence, record):
            db.execute("INSERT INTO ingested_ledgers VALUES (?, ?, ?, ?)",
                       (reset_date, sequence, record.to_xdr_bytes(), 23))

        def read(target=4):
            return read_contract_state(connection, reset, CONTRACT, target, first_ledger=None)

        insert(reset, 2, first)
        insert(reset, 4, third)
        insert(other, 3, second)
        self.assertIs(read(5).state, FieldState.UNAVAILABLE)
        before = read().value
        self.assertEqual(before.first_ledger, 4)
        self.assertFalse(before.complete_history)
        self.assertFalse(before.live_state_complete)
        self.assertEqual(before.entries[0].liveness, "unknown")
        self.assertIs(read_contract_state(connection, reset, CONTRACT, 4).state,
                      FieldState.UNAVAILABLE)

        insert(reset, 3, second)
        after = read().value
        self.assertEqual(after.first_ledger, 2)
        self.assertTrue(after.complete_history)
        self.assertTrue(after.live_state_complete)
        self.assertEqual(after.entries[0].live_until_ledger, 8)
        self.assertEqual(after.entries[0].entry_xdr, before.entries[0].entry_xdr)
        self.assertEqual(after, read_contract_state(connection, reset, CONTRACT, 4).value)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM ingested_ledgers").fetchone()[0], 4)

        # A newly filled gap must not hide corrupt adjacent history.
        bad = ledger(3, bytes(32))
        db.execute("UPDATE ingested_ledgers SET close_meta = ? WHERE reset_date = ? AND sequence = 3",
                   (bad.to_xdr_bytes(), reset))
        with self.assertRaisesRegex(ValueError, "previous-ledger hash"):
            read()
