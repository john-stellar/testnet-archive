"""Claimable balance operations from encoded ledger close records."""
import struct
import unittest

from stellar_sdk import xdr

from tests.ledger.test_ledger_order import ordered_fixture, envelope_hash, processing
from tests.test_search_index import search_index
from ledger_order import _envelopes

ACCOUNT = bytes(4) + bytes([1]) * 32
BALANCE_ID = bytes(4) + bytes([7]) * 32
BIG = 9007199254740993


def operation(kind, payload):
    return xdr.Operation.from_xdr_bytes(struct.pack(">ii", 0, kind) + payload)


def result(code, operations):
    return struct.pack(">qiI", 100, code, len(operations)) + b"".join(operations) + bytes(4)


class ClaimableBalanceOperationTest(unittest.TestCase):
    def test_claimants_exact_predicates_ids_and_result_alignment(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, _, _ = ordered_fixture(version=version)
                arm = getattr(meta, f"v{version}")
                normal, bump = list(_envelopes(meta, arm))
                # AND(absolute time, NOT(relative time)) and a second unconditional claimant.
                predicate = struct.pack(">iiiqiiiq", 1, 2, 4, BIG, 3, 1, 5, -1)
                create = bytes(4) + struct.pack(">qI", BIG, 2) + bytes(4) + ACCOUNT + predicate
                create += bytes(4) + ACCOUNT + bytes(4)
                normal.v1.tx.operations = [operation(14, create), operation(15, BALANCE_ID)]
                inner = bump.fee_bump.tx.inner_tx.v1
                inner.tx.operations = [operation(20, BALANCE_ID)]
                a, b = envelope_hash(normal), envelope_hash(bump)
                inner_hash = envelope_hash(xdr.TransactionEnvelope(xdr.EnvelopeType.ENVELOPE_TYPE_TX, v1=inner))
                arm.tx_processing = [processing(b, version), processing(a, version)]
                arm.tx_processing[0].result.result = xdr.TransactionResult.from_xdr_bytes(
                    struct.pack(">qi", 200, 1) + inner_hash +
                    result(0, [struct.pack(">iii", 0, 20, 0)]) + bytes(4))
                arm.tx_processing[1].result.result = xdr.TransactionResult.from_xdr_bytes(
                    result(-1, [struct.pack(">iii", 0, 14, 0) + BALANCE_ID,
                                struct.pack(">iii", 0, 15, -1)]))
                rows = search_index.ledger_entry(meta)["transaction_operation_claimable_balances"]
                created, claimed = rows[a.hex()]
                self.assertEqual(created["amount"], str(BIG))
                self.assertEqual(created["claimants"][0]["predicate"], {"kind": "and", "children": [
                    {"kind": "absolute", "seconds": str(BIG)},
                    {"kind": "not", "children": [{"kind": "relative", "seconds": "-1"}]}]})
                self.assertEqual(created["claimants"][1]["predicate"], {"kind": "unconditional"})
                self.assertEqual(created["result"]["status"], "rolled-back")
                self.assertEqual(created["result"]["balance_id"], BALANCE_ID.hex())
                self.assertEqual(claimed["balance_id"], BALANCE_ID.hex())
                self.assertEqual(claimed["result"]["status"], "failed")
                self.assertEqual(rows[b.hex()][0]["result"]["status"], "success")
                self.assertEqual(rows[b.hex()][0]["balance_id"], BALANCE_ID.hex())
                arm.tx_processing[1].result.result = xdr.TransactionResult.from_xdr_bytes(
                    result(0, [struct.pack(">iii", 0, 14, 0) + BALANCE_ID,
                               struct.pack(">iii", 0, 15, 0)]))
                rows = search_index.ledger_entry(meta)["transaction_operation_claimable_balances"]
                self.assertEqual(rows[a.hex()][0]["result"]["status"], "success")
                arm.tx_processing.append(arm.tx_processing[1])
                self.assertNotIn(a.hex(), search_index.ledger_entry(meta)["transaction_operation_claimable_balances"])
