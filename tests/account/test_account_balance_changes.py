"""Exercise account balance projection from original ledger metadata."""
import struct
import unittest

from stellar_sdk import StrKey, xdr

from tests.ledger.test_ledger_order import ordered_fixture
from tests.ledger.test_ledger_changes import changes, transaction_meta
from tests.test_event_order import words
from tests.operation.test_operation_trustlines import ACCOUNT, ASSET, BIG, result
from tests.test_search_index import search_index


def mutation(kind, balance, trustline=False, flags=0):
    key = words(1 if trustline else 0) + ACCOUNT + (ASSET if trustline else b"")
    if kind == 2:
        return words(kind) + key
    tail = (struct.pack(">qII", BIG, flags, 0) if trustline else bytes(36))
    return words(kind, 2) + key + struct.pack(">q", balance) + tail + words(0)


class AccountBalanceChangesTest(unittest.TestCase):
    def test_fee_and_committed_trustline_changes_preserve_prior_values(self):
        address = StrKey.encode_ed25519_public_key(ACCOUNT[-32:])
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, _, _ = ordered_fixture(version=version)
                arm = getattr(meta, f"v{version}")
                failed, successful = arm.tx_processing
                failed.fee_processing = changes([mutation(3, BIG), mutation(1, BIG - 100)])
                failed.tx_apply_processing = transaction_meta(0, [], [[mutation(0, 999, True)]], [])
                successful.result.result = xdr.TransactionResult.from_xdr_bytes(
                    result(0, [(11, 0), (11, 0)]))
                successful.tx_apply_processing = transaction_meta(4, [], [
                    [mutation(0, 0, True), mutation(1, BIG, True, 1)],
                    [mutation(3, BIG, True, 1), mutation(1, BIG, True, 1),
                     mutation(2, 0, True)]], [])
                record = search_index.ledger_entry(meta)["account_balance_changes"][address]
                rows = record["rows"]
                self.assertEqual(record["count"], 4)
                self.assertEqual([row["change"] for row in rows], [1, 0, 1, 2])
                self.assertEqual(rows[0]["before"]["balance"], str(BIG))
                self.assertEqual(rows[0]["after"]["balance"], str(BIG - 100))
                self.assertEqual(rows[2]["after"], {"balance": str(BIG), "limit": str(BIG), "flags": 1})
                self.assertEqual(rows[3]["before"]["balance"], str(BIG))
                self.assertIsNone(rows[3]["after"])
                self.assertEqual(rows[2]["asset"]["code_hex"], "55534400")

    def test_missing_prior_and_preview_cap(self):
        meta, _, _ = ordered_fixture()
        arm = meta.v0
        arm.tx_processing[0].fee_processing = changes(
            [mutation(1, i) for i in range(101)])
        address = StrKey.encode_ed25519_public_key(ACCOUNT[-32:])
        detail = search_index.ledger_entry(meta)["account_balance_changes"][address]
        self.assertEqual(detail["count"], 101)
        self.assertEqual(len(detail["rows"]), 100)
        self.assertIsNone(detail["rows"][0]["before"])
        self.assertEqual(detail["rows"][1]["before"]["balance"], "0")
