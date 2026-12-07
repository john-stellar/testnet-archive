"""Exercise event projections from serialized transaction metadata."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from contract_events import (indexed_contract_diagnostics, indexed_contract_events,
                             indexed_diagnostic_availability)
from stellar_sdk import xdr
from test_event_order import diagnostic, v3, v4, vector, words

ADDRESS = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4"
DIGEST = b"a" * 32


def emitted(topic, data):
    return words(0, 1) + bytes(32) + words(1, 0) + vector([topic, topic]) + data


def processing(meta, digest=DIGEST):
    return SimpleNamespace(result=SimpleNamespace(transaction_hash=SimpleNamespace(hash=digest)),
                           tx_apply_processing=meta)


class ContractEventTest(unittest.TestCase):
    def test_exact_order_and_diagnostics_excluded(self):
        topic = words(15, 4) + b"mint"
        data = words(5, 0x200000, 1)
        raw = emitted(topic, data)
        for meta in (v3([raw, raw], [diagnostic(7, False)]),
                     v4([[raw, raw]], [], [diagnostic(7, True)])):
            result = indexed_contract_events(SimpleNamespace(tx_processing=[processing(meta)]))
            rows = result[DIGEST.hex()]
            self.assertEqual([row["event_index"] for row in rows], [0, 1])
            self.assertEqual(rows[0]["address"], ADDRESS)
            self.assertEqual(rows[0]["topics"], [{"xdr_hex": topic.hex()}] * 2)
            self.assertEqual(rows[0]["data"], {"xdr_hex": data.hex()})
            self.assertEqual(rows[0]["operation_index"], 0 if meta.v == 4 else None)

    def test_oversized_values_empty_and_ambiguous_metadata(self):
        large = words(13, 513) + bytes(range(256)) * 2 + b"\xff\x00\x00\x00"
        data = words(14, 516) + b"abcd" * 129
        for meta in (v3([emitted(large, data)], []),
                     v4([[emitted(large, data)]], [], [])):
            row = indexed_contract_events(SimpleNamespace(tx_processing=[processing(meta)]))[DIGEST.hex()][0]
            self.assertEqual([bytes.fromhex(topic["xdr_hex"]) for topic in row["topics"]],
                             [large, large])
            self.assertEqual(bytes.fromhex(row["data"]["xdr_hex"]), data)
        empty = v3([], [])
        self.assertEqual(indexed_contract_events(SimpleNamespace(tx_processing=[processing(empty)])),
                         {DIGEST.hex(): []})
        self.assertEqual(indexed_contract_events(SimpleNamespace(tx_processing=[processing(meta),
                                                                                 processing(empty)])), {})

    def test_diagnostic_stream_preserves_embedded_types_and_call_flags(self):
        topic = words(15, 4) + b"mint"
        data = words(3, 42)
        raw = emitted(topic, data)
        def typed(kind):
            return raw[:40] + words(kind) + raw[44:]

        observations = [words(0) + typed(1), diagnostic(7, True),
                        words(1) + typed(0), words(0) + typed(2)]
        for meta in (v3([typed(0), raw], observations),
                     v4([[typed(0), raw]], [], observations)):
            arm = SimpleNamespace(tx_processing=[processing(meta)])
            committed = indexed_contract_events(arm)[DIGEST.hex()]
            rows = indexed_contract_diagnostics(arm)[DIGEST.hex()]
            self.assertEqual([row["type"] for row in committed], [0, 1])
            self.assertEqual([row["diagnostic_index"] for row in rows], [0, 2, 3])
            self.assertEqual([row["type"] for row in rows], [1, 0, 2])
            self.assertEqual([row["in_successful_contract_call"] for row in rows],
                             [False, True, False])
            self.assertTrue(all(row["address"] == ADDRESS for row in rows))
            self.assertTrue(all(row["data"] == {"xdr_hex": data.hex()} for row in rows))
            self.assertEqual(indexed_contract_diagnostics(SimpleNamespace(
                tx_processing=[processing(meta), processing(meta)])), {})
        self.assertEqual(indexed_contract_diagnostics(SimpleNamespace(
            tx_processing=[processing(v3([], []))])), {DIGEST.hex(): []})

    def test_diagnostic_source_availability_before_contract_filtering(self):
        for meta, expected in (
            (xdr.TransactionMeta.from_xdr_bytes(words(0, 0)), ("unsupported", None)),
            (xdr.TransactionMeta.from_xdr_bytes(words(1, 0, 0)), ("unsupported", None)),
            (xdr.TransactionMeta.from_xdr_bytes(words(2, 0, 0, 0)), ("unsupported", None)),
            (xdr.TransactionMeta.from_xdr_bytes(words(3, 0, 0, 0, 0, 0)), ("not_applicable", None)),
            (v3([], []), ("available", 0)),
            (v4([], [], []), ("available", 0)),
            (v3([], [diagnostic(7, False)]), ("available", 1)),
            (v4([], [], [diagnostic(7, True), diagnostic(8, False)]), ("available", 2)),
        ):
            with self.subTest(version=meta.v, expected=expected):
                arm = SimpleNamespace(tx_processing=[processing(meta)])
                self.assertEqual(indexed_diagnostic_availability(arm),
                                 {DIGEST.hex(): {"state": expected[0], "count": expected[1]}})
                self.assertEqual(indexed_diagnostic_availability(SimpleNamespace(
                    tx_processing=[processing(meta), processing(meta)])), {})
                if meta.v in (3, 4):
                    self.assertEqual(indexed_contract_diagnostics(arm), {DIGEST.hex(): []})
