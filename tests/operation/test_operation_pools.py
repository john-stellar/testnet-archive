"""Exercise liquidity-pool transfer projections with real XDR."""
import struct
import unittest

from stellar_sdk import StrKey, xdr
from tests.operation.test_operation_transfers import search_index, operation
from tests.ledger.test_ledger_order import envelope_hash, ordered_fixture, processing, transaction
from ledger_order import _envelopes


POOL = bytes([9]) * 32
DEPOSIT = POOL + struct.pack(">qqiiii", 2**63 - 1, 0, 1, 3, 2147483647, 7)
WITHDRAW = POOL + struct.pack(">qqq", 9007199254740993, -1, 2**63 - 1)


class OperationPoolsTest(unittest.TestCase):
    def test_exact_bounds_and_fee_bump_source(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, _, _ = ordered_fixture(version=version)
                arm = getattr(meta, f"v{version}")
                ordinary, bump = list(_envelopes(meta, arm))
                ordinary.v1.tx.operations = [
                    operation(22, DEPOSIT), operation(11, struct.pack(">q", 100)),
                    operation(23, WITHDRAW)]
                inner = bump.fee_bump.tx.inner_tx.v1.tx
                override = bytes([3]) * 32
                inner.operations = [xdr.Operation.from_xdr_bytes(
                    struct.pack(">ii", 1, 0) + override + struct.pack(">i", 23) + WITHDRAW)]
                first, second = envelope_hash(ordinary), envelope_hash(bump)
                arm.tx_processing = [processing(second, version), processing(first, version)]
                meta = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
                rows = search_index.ledger_entry(meta)["transaction_operation_transfers"]
                source = StrKey.encode_ed25519_public_key(bytes([1]) * 32)
                withdraw = {"source": source, "pool_id": POOL.hex(),
                            "shares": "9007199254740993", "min_amount_a": "-1",
                            "min_amount_b": str(2**63 - 1)}
                self.assertEqual(rows[first.hex()], [
                    {"source": source, "pool_id": POOL.hex(),
                     "max_amount_a": str(2**63 - 1), "max_amount_b": "0",
                     "min_price": [1, 3], "max_price": [2147483647, 7]},
                    None, withdraw])
                self.assertEqual(rows[second.hex()], [
                    {**withdraw, "source": StrKey.encode_ed25519_public_key(override)}])

    def test_legacy_and_ambiguous_envelopes(self):
        meta, _, _ = ordered_fixture()
        modern = transaction(10, 1).to_xdr_object()
        # Invalid submitted price is still representable; do not repair its denominator.
        modern.v1.tx.operations = [operation(22, POOL + struct.pack(">qqiiii", -1, 0, -2, 0, 3, 4))]
        legacy = xdr.TransactionEnvelope.from_xdr_bytes(
            struct.pack(">i", 0) + modern.v1.tx.to_xdr_bytes()[4:] + bytes(4))
        digest = envelope_hash(legacy)
        meta.v0.tx_set.txs = [legacy]
        meta.v0.tx_processing = [processing(digest)]
        row = search_index.ledger_entry(meta)["transaction_operation_transfers"][digest.hex()][0]
        self.assertEqual(row["min_price"], [-2, 0])
        self.assertEqual(row["max_amount_a"], "-1")
        meta.v0.tx_set.txs.append(modern)
        self.assertNotIn("transaction_operation_transfers", search_index.ledger_entry(meta))
