"""Encoded classic trustline intents and committed metadata across close arms."""
import struct
import unittest
from hashlib import sha256

from stellar_sdk import StrKey, xdr

from tests.ledger.test_ledger_order import ordered_fixture, envelope_hash, processing, transaction
from tests.ledger.test_ledger_changes import transaction_meta
from tests.test_search_index import search_index
from ledger_order import _envelopes

ACCOUNT = bytes(4) + bytes([1]) * 32
ISSUER = bytes(4) + bytes([2]) * 32
ASSET = struct.pack(">i", 1) + b"USD\x00" + ISSUER
POOL_PARAMS = bytes(4) + bytes(4) + ASSET + struct.pack(">i", 30)
BIG = 9007199254740993


def operation(kind, payload):
    return xdr.Operation.from_xdr_bytes(struct.pack(">ii", 0, kind) + payload)


def mutation(kind, limit=BIG, flags=0):
    key = struct.pack(">i", 1) + ACCOUNT + ASSET
    if kind == 2:
        return struct.pack(">i", kind) + key
    return struct.pack(">ii", kind, 2) + key + struct.pack(">qqIII", 0, limit, flags, 0, 0)


def result(code, kinds):
    return struct.pack(">qiI", 100, code, len(kinds)) + b"".join(
        struct.pack(">iii", 0, kind, value) for kind, value in kinds) + bytes(4)


class OperationTrustlinesTest(unittest.TestCase):
    def test_requests_and_mutations_all_close_arms(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, _, _ = ordered_fixture(version=version)
                arm = getattr(meta, f"v{version}")
                normal, bump = list(_envelopes(meta, arm))
                normal.v1.tx.operations = [
                    operation(6, ASSET + struct.pack(">q", BIG)),
                    operation(7, ACCOUNT + struct.pack(">i", 1) + b"USD\x00" + struct.pack(">I", 2)),
                    operation(21, ACCOUNT + ASSET + struct.pack(">II", 1, 4)),
                    operation(6, ASSET + bytes(8)),
                ]
                inner = bump.fee_bump.tx.inner_tx.v1
                inner.tx.operations = [operation(6, struct.pack(">i", 3) + POOL_PARAMS + struct.pack(">q", BIG))]
                a, b = envelope_hash(normal), envelope_hash(bump)
                inner_hash = envelope_hash(xdr.TransactionEnvelope(xdr.EnvelopeType.ENVELOPE_TYPE_TX, v1=inner))
                arm.tx_processing = [processing(b, version), processing(a, version)]
                arm.tx_processing[0].result.result = xdr.TransactionResult.from_xdr_bytes(
                    struct.pack(">qi", 200, 1) + inner_hash + result(0, [(6, 0)]) + bytes(4))
                arm.tx_processing[1].result.result = xdr.TransactionResult.from_xdr_bytes(
                    result(0, [(6, 0), (7, 0), (21, 0), (6, 0)]))
                arm.tx_processing[0].tx_apply_processing = transaction_meta(0, [], [[]], [])
                arm.tx_processing[1].tx_apply_processing = transaction_meta(4, [], [
                    [mutation(0)], [mutation(3), mutation(1, flags=2)],
                    [mutation(1, flags=4)], [mutation(3, flags=4), mutation(2)]], [])
                meta = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
                rows = search_index.ledger_entry(meta)["transaction_operation_trustlines"]
                normal_rows = rows[a.hex()]
                self.assertEqual(normal_rows[0]["limit"], str(BIG))
                self.assertEqual(normal_rows[0]["changes"]["rows"][0]["change"], 0)
                self.assertEqual(normal_rows[1]["authorize"], 2)
                self.assertEqual(normal_rows[1]["code_hex"], "55534400")
                change = normal_rows[1]["changes"]["rows"][0]
                self.assertEqual(change["before"]["flags"], 0)
                self.assertEqual(change["after"]["flags"], 2)
                self.assertEqual(change["change_index"], 1)
                self.assertEqual(normal_rows[2]["clear_flags"], 1)
                self.assertEqual(normal_rows[2]["set_flags"], 4)
                self.assertIsNone(normal_rows[2]["changes"]["rows"][0]["before"])
                self.assertEqual(normal_rows[3]["limit"], "0")
                self.assertIsNone(normal_rows[3]["changes"]["rows"][0]["after"])
                self.assertEqual(rows[b.hex()][0]["asset"], {
                    "kind": "pool", "pool_id": sha256(POOL_PARAMS).hexdigest()})
                self.assertEqual(rows[b.hex()][0]["changes"], {"count": 0, "rows": []})

    def test_legacy_failure_missing_and_ambiguous_results(self):
        meta, _, _ = ordered_fixture()
        modern = transaction(10, 1).to_xdr_object()
        modern.v1.tx.operations.append(operation(6, ASSET + bytes(8)))
        legacy = xdr.TransactionEnvelope.from_xdr_bytes(
            struct.pack(">i", 0) + modern.v1.tx.to_xdr_bytes()[4:] + bytes(4))
        digest = envelope_hash(legacy)
        arm = meta.v0
        arm.tx_set.txs = [legacy]
        arm.tx_processing = [processing(digest)]
        arm.tx_processing[0].tx_apply_processing = transaction_meta(0, [], [[], [mutation(2)]], [])
        def row():
            rows = search_index.ledger_entry(meta)["transaction_operation_trustlines"][digest.hex()]
            self.assertIsNone(rows[0])
            self.assertEqual(rows[1]["source"], StrKey.encode_ed25519_public_key(bytes([1]) * 32))
            return rows[1]
        self.assertEqual(row()["status"], "unavailable")
        self.assertIsNone(row()["changes"])
        arm.tx_processing[0].result.result = xdr.TransactionResult.from_xdr_bytes(result(-1, [(11, -1), (6, 0)]))
        self.assertEqual(row()["status"], "rolled-back")
        self.assertIsNone(row()["changes"])
        arm.tx_processing[0].result.result = xdr.TransactionResult.from_xdr_bytes(result(-1, [(11, 0), (6, -1)]))
        self.assertEqual(row()["status"], "failed")
        arm.tx_processing.append(arm.tx_processing[0])
        self.assertNotIn("transaction_operation_trustlines", search_index.ledger_entry(meta))
