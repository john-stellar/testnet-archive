"""Verify account lifecycle projections from original XDR change vectors."""

import unittest

from stellar_sdk import StrKey, xdr

from tests.ledger.test_ledger_changes import change_fixture, changes, transaction_meta, ttl_change, words
from tests.test_search_index import search_index


def account_change(kind, key):
    account_key = words(0, 0) + key
    if kind == 2:
        return words(kind) + account_key
    return words(kind, 2) + account_key + bytes(8 + 8 + 4 + 4 + 4 + 4 + 4 + 4 + 4 + 4)


class AccountLifecycleTest(unittest.TestCase):
    def test_recorded_mutations_and_failed_operation_exclusion(self):
        key = bytes(range(32))
        address = StrKey.encode_ed25519_public_key(key)
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta = change_fixture(version=version)
                arm = getattr(meta, f"v{version}")
                tx = arm.tx_processing[0]
                tx.fee_processing = changes([account_change(3, key), account_change(0, key),
                                             ttl_change(0), account_change(2, key)])
                tx.tx_apply_processing = transaction_meta(
                    4, [], [[account_change(0, key)]], [])
                entry = search_index.ledger_entry(meta)
                rows = entry["account_lifecycle"]
                self.assertIn(address, entry["account_addresses"])
                self.assertEqual([(r["address"], r["kind"], r["change_index"]) for r in rows],
                                 [(address, "created", 1), (address, "removed", 3)])
                self.assertTrue(all(r["scope"] == "fee_processing" and
                                    r["transaction_index"] == 0 for r in rows))
                tx.result.result.result = xdr.TransactionResultResult(
                    xdr.TransactionResultCode.txSUCCESS, results=[])
                rows = search_index.ledger_entry(meta)["account_lifecycle"]
                self.assertEqual(rows[-1]["scope"], "operation")
                self.assertEqual(rows[-1]["operation_index"], 0)
                self.assertEqual(rows[-1]["kind"], "created")

    def test_unrelated_changes_are_not_account_lifecycle(self):
        self.assertEqual(search_index.ledger_entry(change_fixture())["account_lifecycle"], [])
