"""Exercise archived signature projection using actual XDR, not key inference."""
import importlib.util
import struct
import sys
import unittest
from pathlib import Path

from stellar_sdk import xdr

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from ledger_order import _envelopes, envelope_hash
from transaction_signatures import envelope_signatures
from tests.ledger.test_ledger_order import ordered_fixture, processing, transaction

spec = importlib.util.spec_from_file_location("search_index", Path(__file__).resolve().parents[2] / "tools/search-index.py")
search_index = importlib.util.module_from_spec(spec)
spec.loader.exec_module(search_index)


def signature(hint, data):
    raw = hint + struct.pack(">I", len(data)) + data + bytes((-len(data)) % 4)
    return xdr.DecoratedSignature.from_xdr_bytes(raw)


class TransactionSignaturesTest(unittest.TestCase):
    def test_all_metadata_arms_keep_outer_and_inner_vectors_separate(self):
        hint = bytes.fromhex("00112233")
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, _, _ = ordered_fixture(version=version)
                arm = getattr(meta, f"v{version}")
                first, bump = list(_envelopes(meta, arm))
                first.v1.signatures = [signature(hint, b"abc"), signature(hint, b"")]
                bump.fee_bump.signatures = [signature(hint, bytes(range(64)))]
                bump.fee_bump.tx.inner_tx.v1.signatures = [signature(hint, b"xyz")]
                # Inner signatures are part of the outer fee-bump hash.
                arm.tx_processing = [processing(envelope_hash(env), version)
                                     for env in (bump, first)]
                meta = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
                rows = search_index.ledger_entry(meta)["transaction_signatures"]
                self.assertEqual(rows, {
                    envelope_hash(first).hex(): {"envelope": [
                        {"hint": hint.hex(), "signature": "616263"},
                        {"hint": hint.hex(), "signature": ""},
                    ]},
                    envelope_hash(bump).hex(): {
                        "envelope": [{"hint": hint.hex(), "signature": bytes(range(64)).hex()}],
                        "inner": [{"hint": hint.hex(), "signature": "78797a"}],
                    },
                })

    def test_legacy_empty_vectors_and_ambiguous_or_missing_matches(self):
        modern = transaction(10, 1).to_xdr_object()
        legacy = xdr.TransactionEnvelope.from_xdr_bytes(
            bytes(4) + modern.v1.tx.to_xdr_bytes()[4:] + bytes(4))
        self.assertEqual(envelope_signatures(legacy), {"envelope": []})
        legacy.v0.signatures = [signature(bytes(4), b"\xff")]
        self.assertEqual(envelope_signatures(legacy), {
            "envelope": [{"hint": "00000000", "signature": "ff"}]})
        meta, _, _ = ordered_fixture()
        meta.v0.tx_set.txs = [legacy]
        result = processing(envelope_hash(legacy))
        meta.v0.tx_processing = [result]
        self.assertEqual(search_index.ledger_entry(meta)["transaction_signatures"],
                         {envelope_hash(legacy).hex(): envelope_signatures(legacy)})
        meta.v0.tx_processing.append(result)
        self.assertNotIn("transaction_signatures", search_index.ledger_entry(meta))
        meta.v0.tx_processing.pop()
        meta.v0.tx_set.txs.append(legacy)
        self.assertNotIn("transaction_signatures", search_index.ledger_entry(meta))
        meta.v0.tx_set.txs = []
        self.assertNotIn("transaction_signatures", search_index.ledger_entry(meta))
