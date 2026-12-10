"""Verify transaction-local event indexes using actual serialized XDR."""

import struct
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

from stellar_sdk import xdr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from event_order import ordered_events
from ledger_order import ordered_transactions
from tests.ledger.test_ledger_order import ordered_fixture


def words(*values):
    return struct.pack(">" + "I" * len(values), *values)


def vector(items):
    return words(len(items)) + b"".join(items)


def event(value, kind=1):
    # Extension 0, absent contract ID, type, body v0, no topics, SCV_U32.
    return words(0, 0, kind, 0, 0, 3, value)


def diagnostic(value, successful):
    return words(int(successful)) + event(value, 2)


def v3(events, diagnostics):
    return xdr.TransactionMeta.from_xdr_bytes(
        words(3, 0, 0, 0, 0, 1, 0) + vector(events)
        + words(1) + vector(diagnostics))


def v4(operations, transaction_events, diagnostics):
    return xdr.TransactionMeta.from_xdr_bytes(
        words(4, 0, 0)
        + vector([words(0, 0) + vector(events) for events in operations])
        + words(0, 0) + vector([words(stage) + e for stage, e in transaction_events])
        + vector(diagnostics))


class EventOrderTest(unittest.TestCase):
    def test_legacy_and_absent_soroban_metadata(self):
        for raw in (words(0, 0), words(1, 0, 0), words(2, 0, 0, 0),
                    words(3, 0, 0, 0, 0, 0)):
            self.assertEqual(ordered_events(xdr.TransactionMeta.from_xdr_bytes(raw)),
                             ((), ()))
        with self.assertRaisesRegex(ValueError, "version"):
            ordered_events(SimpleNamespace(v=99))

    def test_v3_duplicate_events_and_independent_diagnostics(self):
        repeated = event(7)
        observations = [diagnostic(8, False), diagnostic(8, True)]
        committed, diagnostics = ordered_events(v3([repeated, repeated], observations))
        self.assertEqual([e.event_index for e in committed], [0, 1])
        self.assertEqual([e.source_index for e in committed], [0, 1])
        self.assertEqual([e.event_xdr for e in committed], [repeated, repeated])
        self.assertEqual([e.diagnostic_index for e in diagnostics], [0, 1])
        self.assertEqual([e.diagnostic_xdr for e in diagnostics], observations)

    def test_v4_stages_operations_and_original_vector_positions(self):
        repeated = event(2)
        tx = [(2, event(9)), (0, event(1)), (1, event(8)), (0, event(6))]
        meta = v4([[repeated, repeated], [], [event(3)]], tx, [diagnostic(4, False)])
        committed, diagnostics = ordered_events(meta)
        self.assertEqual([e.event_index for e in committed], list(range(7)))
        self.assertEqual([e.event_xdr for e in committed],
                         [event(1), event(6), repeated, repeated, event(3),
                          event(8), event(9)])
        self.assertEqual([e.stage for e in committed], [0, 0, None, None, None, 1, 2])
        self.assertEqual([e.operation_index for e in committed],
                         [None, None, 0, 0, 2, None, None])
        self.assertEqual([e.source_index for e in committed], [1, 3, 0, 1, 0, 2, 0])
        self.assertEqual([e.diagnostic_index for e in diagnostics], [0])
        self.assertEqual(ordered_events(xdr.TransactionMeta.from_xdr_bytes(
            meta.to_xdr_bytes())), (committed, diagnostics))

    def test_diagnostic_cannot_enter_committed_stream(self):
        with self.assertRaisesRegex(ValueError, "Non-committed"):
            ordered_events(v3([event(1, 2)], []))

    def test_indexes_restart_for_each_transaction_in_apply_order(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, _, hashes = ordered_fixture(version=version)
                processing = getattr(meta, f"v{version}").tx_processing
                processing[0].tx_apply_processing = v3([event(3), event(3)], [])
                processing[1].tx_apply_processing = v4([[event(4)]], [], [])
                rows = ordered_transactions(xdr.LedgerCloseMeta.from_xdr_bytes(
                    meta.to_xdr_bytes()))
                self.assertEqual([row.transaction_hash for row in rows], hashes)
                self.assertEqual([[e.event_index for e in row.events] for row in rows],
                                 [[0, 1], [0]])
