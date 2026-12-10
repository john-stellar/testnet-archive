"""Historical account state requires complete, reset-qualified XDR evidence."""

import hashlib
import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

from stellar_sdk import xdr

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from account_state import (AccountBaseline, AccountStateUnavailable,
                           read_account_state, reconstruct_account_state)
from tests.ledger.test_ledger_chain import ledger
from tests.ledger.test_ledger_changes import words, vector

RESET = "2026-08-14"
ACCOUNT = bytes(range(32))
OTHER = bytes(reversed(ACCOUNT))


def entry(sequence, balance, account=ACCOUNT):
    # ACCOUNT entry with the exact int64 balance and sequence, empty signers.
    return (words(sequence, 0, 0) + account + struct.pack(">q", balance)
            + bytes(8 + 4 + 4 + 4 + 4 + 4 + 4 + 4) + words(0))


def account_change(kind, sequence, balance=0, account=ACCOUNT):
    if kind == 2:
        return words(2, 0, 0) + account
    return words(kind) + entry(sequence, balance, account)


def trustline(sequence, balance):
    return (words(sequence, 1, 0) + ACCOUNT + words(1) + b"USD\0"
            + words(0) + OTHER + struct.pack(">qq", balance, 10000) + words(0, 0, 0))


def close(sequence, previous, changes=()):
    raw, digest = ledger(sequence, previous)
    meta = xdr.LedgerCloseMeta.from_xdr_bytes(raw)
    if changes:
        meta.v0.upgrades_processing = [xdr.UpgradeEntryMeta.from_xdr_bytes(
            words(1, 23) + vector(changes))]
    return (sequence, meta.to_xdr_bytes(), meta.v0.ledger_header.header.ledger_version.uint32), digest


class HistoricalAccountStateTest(unittest.TestCase):
    def test_creation_updates_unrelated_changes_and_removal(self):
        first, h2 = close(2, bytes(32), [
            account_change(0, 2, 9007199254740993),
            words(0) + trustline(2, 7),
            account_change(0, 2, 25, OTHER)])
        second, h3 = close(3, h2, [
            account_change(3, 2, 9007199254740993),
            account_change(1, 3, 9007199254740994)])
        third, h4 = close(4, h3, [
            words(2) + words(1, 0) + ACCOUNT + words(1) + b"USD\0" + words(0) + OTHER,
            account_change(2, 4)])
        state = reconstruct_account_state(RESET, ACCOUNT, 2, 3, [first, second])
        self.assertTrue(state.exists)
        self.assertEqual(state.entries, (entry(3, 9007199254740994), trustline(2, 7)))
        self.assertEqual((state.anchor_sequence, state.ledger_hash), (2, h3))
        deleted = reconstruct_account_state(RESET, ACCOUNT, 2, 4, [first, second, third])
        self.assertFalse(deleted.exists)
        self.assertEqual(deleted.entries, ())
        self.assertEqual(deleted.ledger_hash, h4)

    def test_trusted_baseline_and_empty_ledger(self):
        baseline = AccountBaseline(RESET, ACCOUNT, 9, bytes(32),
                                   (entry(9, 10), trustline(9, 4)), "trusted snapshot")
        row, digest = close(10, baseline.ledger_hash)
        state = reconstruct_account_state(RESET, ACCOUNT, 10, 10, [row], baseline=baseline)
        self.assertEqual(state.entries, baseline.entries)
        self.assertEqual((state.anchor_sequence, state.provenance), (9, "trusted snapshot"))
        self.assertEqual(state.ledger_hash, digest)
        db = Mock()
        db.execute.return_value = iter([row])
        self.assertEqual(read_account_state(db, RESET, ACCOUNT, 10, 10, baseline=baseline), state)
        self.assertEqual(db.execute.call_args.args[1], (RESET, 10, 10))
        with self.assertRaisesRegex(AccountStateUnavailable, "Baseline identity"):
            reconstruct_account_state("2026-09-01", ACCOUNT, 10, 10, [row], baseline=baseline)

    def test_reject_gaps_unanchored_updates_and_inconsistent_images(self):
        first, h2 = close(2, bytes(32), [account_change(0, 2, 10)])
        second, h3 = close(3, h2, [account_change(1, 3, 11)])
        wrong, _ = close(3, bytes(32))
        inconsistent, _ = close(3, h2, [account_change(3, 2, 999)])
        empty, _ = close(2, bytes(32))
        for target, records in ((3, [first]), (3, [second]), (3, [first, first]),
                                (3, [first, wrong]), (3, [first, inconsistent]),
                                (2, [empty]), (2, [(2, first[1] + words(0), first[2])]),
                                (2, [(2, first[1], first[2] + 1)])):
            with self.subTest(target=target, records=len(records)):
                with self.assertRaises(AccountStateUnavailable):
                    reconstruct_account_state(RESET, ACCOUNT, 2, target, records)
        with self.assertRaises(AccountStateUnavailable):
            reconstruct_account_state(RESET, ACCOUNT, 3, 3, [second])
        self.assertEqual(reconstruct_account_state(RESET, ACCOUNT, 2, 3,
                                                   [first, second]).ledger_hash, h3)
