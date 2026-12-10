"""Regression coverage for real memo/precondition XDR and envelope matching."""
import importlib.util
import struct
import sys
import unittest
from pathlib import Path

from stellar_sdk import xdr

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from ledger_order import envelope_hash
from transaction_conditions import transaction_conditions
from tests.ledger.test_ledger_order import ordered_fixture, processing, transaction

spec = importlib.util.spec_from_file_location("search_index", Path(__file__).resolve().parents[2] / "tools/search-index.py")
search_index = importlib.util.module_from_spec(spec)
spec.loader.exec_module(search_index)


class TransactionConditionsTest(unittest.TestCase):
    def test_all_metadata_arms_match_outer_hash_and_inner_conditions(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, envelopes, order = ordered_fixture(version=version)
                details = search_index.ledger_entry(meta)["transaction_memo_preconditions"]
                self.assertEqual(set(details), {digest.hex() for digest in order})
                for envelope in envelopes:
                    tx = (envelope.v1.tx if envelope.v1 is not None else
                          envelope.fee_bump.tx.inner_tx.v1.tx)
                    self.assertEqual(details[envelope_hash(envelope).hex()], {
                        "memo_xdr": tx.memo.to_xdr_bytes().hex(),
                        "preconditions_xdr": tx.cond.to_xdr_bytes().hex(),
                    })

    def test_legacy_time_bounds_and_all_memo_arms(self):
        modern = transaction(10, 1).to_xdr_object()
        for raw in (bytes(4), struct.pack(">II", 1, 3) + b"a\xffb\0",
                    struct.pack(">IQ", 2, 2**64 - 1), struct.pack(">I", 3) + bytes(32),
                    struct.pack(">I", 4) + bytes([255]) * 32):
            modern.v1.tx.memo = xdr.Memo.from_xdr_bytes(raw)
            legacy = xdr.TransactionEnvelope.from_xdr_bytes(
                bytes(4) + modern.v1.tx.to_xdr_bytes()[4:] + bytes(4))
            self.assertEqual(transaction_conditions(legacy), {
                "memo_xdr": raw.hex(), "preconditions_xdr": modern.v1.tx.cond.to_xdr_bytes().hex()
            })
        legacy.v0.tx.time_bounds = None
        self.assertEqual(transaction_conditions(legacy)["preconditions_xdr"], "00000000")

    def test_v2_and_missing_or_ambiguous_envelopes(self):
        meta, envelopes, _ = ordered_fixture()
        envelope = envelopes[0]
        # V2 with optional time/ledger bounds and signed minimum sequence.
        raw = (struct.pack(">IIQQ", 2, 1, 1, 2**64 - 1) +
               struct.pack(">IIIIqQII", 1, 2, 5, 1, -1, 2**64 - 1, 7, 0))
        envelope.v1.tx.cond = xdr.Preconditions.from_xdr_bytes(raw)
        envelope.v1.tx.memo = xdr.Memo.from_xdr_bytes(struct.pack(">IQ", 2, 2**64 - 1))
        digest = envelope_hash(envelope)
        meta.v0.tx_processing = [processing(digest)]
        self.assertEqual(search_index.ledger_entry(meta)["transaction_memo_preconditions"][digest.hex()], {
            "memo_xdr": (struct.pack(">IQ", 2, 2**64 - 1)).hex(), "preconditions_xdr": raw.hex()
        })
        meta.v0.tx_set.txs.append(envelope)
        self.assertNotIn("transaction_memo_preconditions", search_index.ledger_entry(meta))
        meta.v0.tx_set.txs = []
        self.assertNotIn("transaction_memo_preconditions", search_index.ledger_entry(meta))
