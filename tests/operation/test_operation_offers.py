"""Real encoded XDR offer results, including legacy and fee-bump claims."""

import struct
import unittest

from stellar_sdk import xdr

from tests.ledger.test_ledger_order import ordered_fixture, processing, envelope_hash
from ledger_order import _envelopes, _operations
from operation_offers import indexedOperationOffers

NATIVE = bytes(4)
USD = struct.pack(">i", 1) + b"USD\x00" + bytes(36)
BIG = 9007199254740993


def offer_op(kind, amount, identifier):
    raw = struct.pack(">ii", 0, kind) + NATIVE + USD + struct.pack(">qii", amount, 2, 3)
    if kind != 4:
        raw += struct.pack(">q", identifier)
    return xdr.Operation.from_xdr_bytes(raw)


def claim(kind):
    if kind == 0:
        party = bytes([1]) * 32 + struct.pack(">q", BIG)
    elif kind == 1:
        party = bytes(4) + bytes([2]) * 32 + struct.pack(">q", BIG)
    else:
        party = bytes([3]) * 32
    return struct.pack(">i", kind) + party + NATIVE + struct.pack(">q", BIG) + USD + struct.pack(">q", 7)


def success(kind, effect, claims=()):
    raw = struct.pack(">iiiI", 0, kind, 0, len(claims)) + b"".join(claims) + struct.pack(">i", effect)
    if effect != 2:
        raw += bytes(36) + struct.pack(">q", BIG) + NATIVE + USD + struct.pack(">qiiII", 42, 2, 3, 0, 0)
    return raw


def result_payload(code, results):
    return struct.pack(">qiI", 100, code, len(results)) + b"".join(results) + bytes(4)


class OperationOffersTest(unittest.TestCase):
    def test_offer_results_in_original_order_all_metadata_arms(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, _, _ = ordered_fixture(version=version)
                arm = getattr(meta, f"v{version}")
                ordinary, bump = list(_envelopes(meta, arm))
                ordinary.v1.tx.operations = [offer_op(3, BIG, 0), offer_op(12, 42, BIG),
                                             offer_op(3, 0, BIG), offer_op(4, 1, 0)]
                inner = bump.fee_bump.tx.inner_tx.v1
                inner.tx.operations = [offer_op(3, 9, 0)]
                normal_hash, bump_hash = envelope_hash(ordinary), envelope_hash(bump)
                inner_hash = envelope_hash(xdr.TransactionEnvelope(xdr.EnvelopeType.ENVELOPE_TYPE_TX, v1=inner))
                arm.tx_processing = [processing(bump_hash, version), processing(normal_hash, version)]
                arm.tx_processing[0].result.result = xdr.TransactionResult.from_xdr_bytes(
                    struct.pack(">qi", 200, 1) + inner_hash + result_payload(0, [success(3, 2)]) + bytes(4))
                arm.tx_processing[1].result.result = xdr.TransactionResult.from_xdr_bytes(result_payload(0, [
                    success(3, 0, [claim(0), claim(1), claim(2)]), success(12, 1),
                    success(3, 2), success(4, 2)]))
                meta = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
                details = indexedOperationOffers(meta, getattr(meta, f"v{version}"))["transaction_operation_offers"]
                rows = details[normal_hash.hex()]
                self.assertEqual([row["result"]["effect"] for row in rows], [0, 1, 2, 2])
                self.assertEqual(rows[0]["amount_units"], str(BIG))
                self.assertEqual(rows[1]["offer_id"], str(BIG))
                self.assertEqual(rows[1]["result"]["remaining"]["price"], [2, 3])
                self.assertEqual(rows[2]["amount_units"], "0")
                self.assertIsNone(rows[2]["result"]["remaining"])
                self.assertEqual(rows[2]["result"]["claims"], [])
                self.assertEqual(rows[3]["offer_id"], "0")
                claims = rows[0]["result"]["claims"]
                self.assertEqual([c["kind"] for c in claims], [0, 1, 2])
                self.assertEqual(claims[0]["offer_id"], str(BIG))
                self.assertEqual(claims[2]["pool_id"], "03" * 32)
                self.assertEqual(claims[1]["sold_units"], str(BIG))
                self.assertTrue(claims[1]["bought"].startswith("USD:G"))
                self.assertTrue(details[bump_hash.hex()][0]["result"]["committed"])

    def test_failed_and_misaligned_results_are_not_committed(self):
        meta, _, _ = ordered_fixture()
        arm = meta.v0
        envelope = arm.tx_set.txs[0]
        envelope.v1.tx.operations = [offer_op(3, 1, 0), offer_op(3, 0, BIG)]
        digest = envelope_hash(envelope)
        arm.tx_processing = [processing(digest)]
        def rows():
            return indexedOperationOffers(meta, arm)["transaction_operation_offers"][digest.hex()]
        self.assertIsNone(rows()[0]["result"])
        arm.tx_processing[0].result.result = xdr.TransactionResult.from_xdr_bytes(
            result_payload(-1, [success(3, 0, [claim(1)]), struct.pack(">iii", 0, 3, -1)]))
        self.assertFalse(rows()[0]["result"]["committed"])
        self.assertEqual(len(rows()[0]["result"]["claims"]), 1)
        self.assertIsNone(rows()[1]["result"]["claims"])
        arm.tx_processing[0].result.result = xdr.TransactionResult.from_xdr_bytes(
            result_payload(0, [success(3, 2)]))
        self.assertTrue(all(row["result"] is None for row in rows()))
        arm.tx_processing[0].result.result = xdr.TransactionResult.from_xdr_bytes(
            result_payload(0, [success(12, 2), success(3, 2)]))
        self.assertTrue(all(row["result"] is None for row in rows()))
        arm.tx_processing.append(arm.tx_processing[0])
        self.assertEqual(indexedOperationOffers(meta, arm), {})

    def test_legacy_envelope_and_non_offer_positions(self):
        from tests.ledger.test_ledger_order import transaction
        from tests.transaction.test_transaction_operations import search_index
        meta, _, _ = ordered_fixture()
        modern = transaction(10, 1).to_xdr_object()
        modern.v1.tx.operations.append(offer_op(3, 1, 0))
        legacy = xdr.TransactionEnvelope.from_xdr_bytes(
            struct.pack(">i", 0) + modern.v1.tx.to_xdr_bytes()[4:] + bytes(4))
        digest = envelope_hash(legacy)
        meta.v0.tx_set.txs = [legacy]
        meta.v0.tx_processing = [processing(digest)]
        meta.v0.tx_processing[0].result.result = xdr.TransactionResult.from_xdr_bytes(
            result_payload(0, [struct.pack(">iii", 0, 11, 0), success(3, 2)]))
        meta = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
        entry = search_index.ledger_entry(meta)
        rows = entry["transaction_operation_offers"][digest.hex()]
        self.assertIsNone(rows[0])
        self.assertEqual(rows[1]["result"]["effect"], 2)
        self.assertEqual(entry["transaction_operations"][digest.hex()], ["BUMP_SEQUENCE", "MANAGE_SELL_OFFER"])
