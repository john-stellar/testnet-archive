"""Test fee-bump envelope identity with real SDK XDR across metadata arms."""

import unittest

from stellar_sdk import StrKey, xdr

from tests.ledger.test_ledger_order import ordered_fixture, processing, transaction
from tests.test_search_index import search_index
from ledger_order import envelope_hash
from transaction_envelopes import envelope_details, muxed_address


class TransactionEnvelopeTest(unittest.TestCase):
    def test_fee_bump_matches_outer_hash_and_preserves_inner_fields(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, envelopes, order = ordered_fixture(version=version)
                entry = search_index.ledger_entry(meta)
                details = entry["transaction_envelopes"]
                outer, ordinary = (digest.hex() for digest in order)
                self.assertEqual(set(details), {outer, ordinary})
                self.assertEqual(details[ordinary], {"type": "v1"})
                inner = envelopes[1].fee_bump.tx.inner_tx.v1.tx
                self.assertEqual(details[outer], {
                    "type": "fee-bump",
                    "fee_source": StrKey.encode_ed25519_public_key(bytes([2]) * 32),
                    "inner_hash": transaction(20, 1).hash().hex(),
                    "inner_source": StrKey.encode_ed25519_public_key(bytes([1]) * 32),
                    "inner_sequence": "21",
                    "inner_fee_bid_stroops": str(inner.fee.uint32),
                    "inner_operation_count": 1,
                })
                self.assertNotIn(details[outer]["inner_hash"], entry["transaction_hashes"])

    def test_legacy_muxed_and_exact_signed_sequence(self):
        modern = transaction(10, 1).to_xdr_object()
        legacy = xdr.TransactionEnvelope.from_xdr_bytes(
            bytes(4) + modern.v1.tx.to_xdr_bytes()[4:] + bytes(4))
        self.assertEqual(envelope_details(legacy), {"type": "v0"})
        _, envelopes, _ = ordered_fixture()
        bump = envelopes[1]
        muxed = xdr.MuxedAccount.from_xdr_bytes(
            bytes.fromhex("00000100") + (2**64 - 1).to_bytes(8, "big") + bytes([3]) * 32)
        bump.fee_bump.tx.fee_source = muxed
        bump.fee_bump.tx.inner_tx.v1.tx.source_account = muxed
        bump.fee_bump.tx.inner_tx.v1.tx.seq_num = xdr.SequenceNumber(xdr.Int64(2**63 - 1))
        expected = StrKey.encode_med25519_public_key(bytes([3]) * 32 + bytes([255]) * 8)
        self.assertEqual(muxed_address(muxed), expected)
        self.assertEqual(envelope_details(bump)["fee_source"], expected)
        self.assertEqual(envelope_details(bump)["inner_source"], expected)
        self.assertEqual(envelope_details(bump)["inner_sequence"], str(2**63 - 1))

    def test_missing_duplicate_and_unmatched_envelopes(self):
        meta, envelopes, _ = ordered_fixture()
        bump = envelopes[1]
        digest = envelope_hash(bump)
        meta.v0.tx_processing = [processing(digest)]
        meta.v0.tx_set.txs = [bump, bump]
        self.assertNotIn("transaction_envelopes", search_index.ledger_entry(meta))
        meta.v0.tx_set.txs = [bump]
        meta.v0.tx_processing.append(processing(digest))
        self.assertNotIn("transaction_envelopes", search_index.ledger_entry(meta))
        meta.v0.tx_processing = [processing(digest)]
        meta.v0.tx_set.txs = [envelopes[0]]
        self.assertNotIn("transaction_envelopes", search_index.ledger_entry(meta))
