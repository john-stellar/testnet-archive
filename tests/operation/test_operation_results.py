"""Exercise result arms and operation-local effects with encoded XDR."""

import struct
import unittest

from stellar_sdk import xdr

from tests.ledger.test_ledger_order import ordered_fixture, processing, envelope_hash
from tests.ledger.test_ledger_changes import transaction_meta
from tests.operation.test_operation_trustlines import mutation
from tests.test_search_index import search_index
from ledger_order import _envelopes


def payload(code, results):
    return struct.pack(">qiI", 100, code, len(results)) + b"".join(results) + bytes(4)


def bump_result(code):
    return struct.pack(">iii", 0, 11, code)


class OperationResultsTest(unittest.TestCase):
    def test_aligned_results_and_effects_across_close_arms(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, _, _ = ordered_fixture(version=version)
                arm = getattr(meta, f"v{version}")
                normal, bump = list(_envelopes(meta, arm))
                a, b = envelope_hash(normal), envelope_hash(bump)
                inner = xdr.TransactionEnvelope(xdr.EnvelopeType.ENVELOPE_TYPE_TX,
                                                v1=bump.fee_bump.tx.inner_tx.v1)
                arm.tx_processing = [processing(b, version), processing(a, version)]
                arm.tx_processing[0].result.result = xdr.TransactionResult.from_xdr_bytes(
                    struct.pack(">qi", 200, 1) + envelope_hash(inner) +
                    payload(0, [bump_result(0)]) + bytes(4))
                arm.tx_processing[1].result.result = xdr.TransactionResult.from_xdr_bytes(
                    payload(0, [bump_result(0), bump_result(0)]))
                arm.tx_processing[0].tx_apply_processing = transaction_meta(0, [], [[]], [])
                arm.tx_processing[1].tx_apply_processing = transaction_meta(
                    4, [mutation(0)], [[mutation(3), mutation(1), mutation(1)], []], [mutation(2)])
                meta = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
                rows = search_index.ledger_entry(meta)["transaction_operation_results"]
                self.assertEqual(rows[a.hex()][0], {
                    "outer": {"name": "opINNER", "code": 0},
                    "inner": {"name": "BUMP_SEQUENCE_SUCCESS", "code": 0},
                    "applied": True, "effects": [[1, "TRUSTLINE", 2]]})
                self.assertEqual(rows[a.hex()][1]["effects"], [])
                self.assertEqual(rows[b.hex()][0]["effects"], [])

    def test_failed_missing_and_misaligned_results(self):
        meta, _, _ = ordered_fixture()
        arm = meta.v0
        normal = arm.tx_set.txs[0]
        digest = envelope_hash(normal)
        arm.tx_processing = [processing(digest)]
        arm.tx_processing[0].tx_apply_processing = transaction_meta(0, [], [[mutation(0)], []], [])
        def rows():
            return search_index.ledger_entry(meta).get("transaction_operation_results", {})
        self.assertEqual(rows(), {})
        arm.tx_processing[0].result.result = xdr.TransactionResult.from_xdr_bytes(
            payload(-1, [bump_result(0), struct.pack(">i", -1)]))
        self.assertFalse(rows()[digest.hex()][0]["applied"])
        self.assertIsNone(rows()[digest.hex()][0]["effects"])
        self.assertEqual(rows()[digest.hex()][1]["outer"]["code"], -1)
        self.assertIsNone(rows()[digest.hex()][1]["inner"])
        arm.tx_processing[0].result.result = xdr.TransactionResult.from_xdr_bytes(
            payload(0, [bump_result(0)]))
        self.assertEqual(rows(), {})
        arm.tx_processing[0].result.result = xdr.TransactionResult.from_xdr_bytes(
            payload(0, [bump_result(0), bump_result(0)]))
        arm.tx_processing[0].tx_apply_processing = transaction_meta(0, [], [[]], [])
        self.assertIsNone(rows()[digest.hex()][0]["effects"])
        arm.tx_processing.append(arm.tx_processing[0])
        self.assertEqual(rows(), {})
