"""Exercise original change vectors, keys, and reset-qualified reads with real XDR."""

import struct
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from stellar_sdk import xdr

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from ledger_changes import extract_ledger_changes, ledger_key, read_ledger_changes
from tests.test_event_order import words, vector
from tests.ledger.test_ledger_order import ordered_fixture
from tests.verify.test_verify_ledger_records import record


HASH = bytes(range(32))
TTL_KEY = words(9) + HASH


def ttl_change(kind, live_until=200):
    if kind == 2:
        return words(kind) + TTL_KEY
    return words(kind, 2) + TTL_KEY + words(live_until, 0)


def changes(items):
    return xdr.LedgerEntryChanges.from_xdr_bytes(vector(items))


def transaction_meta(version, before, operations, after):
    vectors = vector([vector(items) for items in operations])
    if version == 0:
        raw = words(0) + vectors
    elif version == 1:
        raw = words(1) + vector(before) + vectors
    elif version == 2:
        raw = words(2) + vector(before) + vectors + vector(after)
    elif version == 3:
        raw = words(3, 0) + vector(before) + vectors + vector(after) + words(0)
    else:
        raw = (words(4, 0) + vector(before)
               + vector([words(0) + vector(items) + words(0) for items in operations])
               + vector(after) + words(0, 0, 0))
    return xdr.TransactionMeta.from_xdr_bytes(raw)


def change_fixture(sequence=2, version=2, tx_version=4):
    meta, _, _ = ordered_fixture(sequence=sequence, version=version)
    arm = getattr(meta, f"v{version}")
    arm.tx_processing[0].fee_processing = changes([ttl_change(3), ttl_change(1)])
    arm.tx_processing[0].tx_apply_processing = transaction_meta(
        tx_version, [ttl_change(0)], [[ttl_change(3), ttl_change(1), ttl_change(1)], []],
        [ttl_change(2)])
    if version == 2:
        arm.tx_processing[0].post_tx_apply_fee_processing = changes([ttl_change(4)])
    arm.upgrades_processing = [xdr.UpgradeEntryMeta.from_xdr_bytes(
        words(1, 23) + vector([ttl_change(0)]))]
    return xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())


class LedgerChangeTest(unittest.TestCase):
    def test_all_metadata_versions_and_original_positions(self):
        for version in (0, 1, 2):
            for tx_version in range(5):
                with self.subTest(version=version, tx_version=tx_version):
                    meta = change_fixture(version=version, tx_version=tx_version)
                    streams = extract_ledger_changes(meta)
                    self.assertEqual([s.stream_index for s in streams], list(range(len(streams))))
                    first = [s for s in streams if s.transaction_index == 0]
                    expected = ["fee_processing"]
                    if tx_version >= 1:
                        expected.append("transaction_before")
                    expected += ["operation", "operation"]
                    if tx_version >= 2:
                        expected.append("transaction_after")
                    if version == 2:
                        expected.append("post_transaction_fee_processing")
                    self.assertEqual([s.scope for s in first], expected)
                    ops = [s for s in first if s.scope == "operation"]
                    self.assertEqual([s.operation_index for s in ops], [0, 1])
                    self.assertEqual(ops[1].changes, ())
                    self.assertEqual([c.change_index for c in ops[0].changes], [0, 1, 2])
                    self.assertEqual([c.change_type for c in ops[0].changes], [3, 1, 1])
                    self.assertEqual([c.change_xdr for c in ops[0].changes],
                                     [ttl_change(3), ttl_change(1), ttl_change(1)])
                    self.assertEqual([c.ledger_key_xdr for s in streams for c in s.changes],
                                     [TTL_KEY] * sum(len(s.changes) for s in streams))
                    self.assertEqual(streams[-1].scope, "upgrade")
                    self.assertEqual(streams[-1].upgrade_index, 0)
                    self.assertIsNone(streams[-1].transaction_index)
                    self.assertEqual(streams[-1].changes[0].change_xdr, ttl_change(0))
                    self.assertEqual(first[0].changes[0].change_type, 3)
                    self.assertEqual(first[0].changes[1].change_type, 1)
                    if tx_version >= 2:
                        self.assertEqual(next(s for s in first if s.scope == "transaction_after")
                                         .changes[0].change_xdr, ttl_change(2))
                    if version == 2:
                        self.assertEqual(first[-1].changes[0].change_xdr, ttl_change(4))

    def test_key_derivation_for_all_entry_types(self):
        # Synthetic, structurally valid XDR entries; payloads are not consensus proofs.
        account = words(0) + HASH
        asset = words(1) + b"USD\0" + account
        name = words(3) + b"key\0"
        value = words(1) + b"v\0\0\0"
        balance_id = words(0) + HASH
        contract = words(1) + HASH
        scval = words(3, 99)
        fixtures = [
            (0, account + bytes(8 + 8 + 4 + 4 + 4 + 4 + 4 + 4 + 4), account),
            (1, account + asset + bytes(8 + 8 + 4 + 4), account + asset),
            (2, account + struct.pack(">q", 9) + words(0, 0) + bytes(8)
                + words(1, 1, 0, 0), account + struct.pack(">q", 9)),
            (3, account + name + value + words(0), account + name),
            (4, balance_id + words(0, 0) + bytes(8) + words(0), balance_id),
            (5, HASH + words(0, 0, 0, 30) + bytes(32), HASH),
            (6, words(0) + contract + scval + words(1) + words(3, 123),
                contract + scval + words(1)),
            (7, words(0) + HASH + words(0), HASH),
            (8, words(0, 123), words(0)),
            (9, HASH + words(200), HASH),
        ]
        for kind, body, key in fixtures:
            with self.subTest(kind=kind):
                raw = words(2, kind) + body + words(0)
                entry = xdr.LedgerEntry.from_xdr_bytes(raw)
                self.assertEqual(entry.to_xdr_bytes(), raw)
                self.assertEqual(ledger_key(entry).to_xdr_bytes(), words(kind) + key)
                self.assertEqual(xdr.LedgerKey.from_xdr_bytes(words(kind) + key).to_xdr_bytes(),
                                 words(kind) + key)

    def test_missing_empty_and_mismatched_retained_ledger(self):
        db = Mock()
        db.execute.return_value.fetchone.return_value = None
        self.assertIsNone(read_ledger_changes(db, "2025-08-14", 2))
        db.execute.assert_called_once_with(
            "SELECT close_meta, protocol_version FROM ingested_ledgers "
            "WHERE reset_date = %s AND sequence = %s", ("2025-08-14", 2))
        db.execute.return_value.fetchone.return_value = (record(2), 0)
        self.assertEqual(read_ledger_changes(db, "2025-06-18", 2), ())
        for payload, protocol in ((record(3), 0), (record(2), 1), (record(2) + words(0), 0)):
            db.execute.return_value.fetchone.return_value = (payload, protocol)
            with self.assertRaises(ValueError):
                read_ledger_changes(db, "2025-06-18", 2)
        with self.assertRaisesRegex(ValueError, "version"):
            extract_ledger_changes(SimpleNamespace(v=99))
