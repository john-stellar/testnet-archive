"""Exercise recorded account configuration changes using serialized ledger metadata."""

import struct
import unittest

from stellar_sdk import StrKey, xdr

from tests.test_event_order import words, vector
from tests.ledger.test_ledger_changes import change_fixture, transaction_meta
from tests.test_search_index import search_index


KEY = bytes(range(32))


def account_change(kind, flags=0, weight=1, balance=100, signers=()):
    account = words(0) + KEY
    if kind == 2:
        return words(kind, 0) + account
    body = (account + struct.pack(">qq", balance, 1) + words(0, 0, flags, 0)
            + bytes([weight, 1, 2, 3]) + vector([
                words(0) + key + words(value) for key, value in signers])
            + words(0))
    return words(kind, 2, 0) + body + words(0)


class AccountConfigurationChangesTest(unittest.TestCase):
    def test_actual_configuration_and_missing_prior(self):
        meta = change_fixture()
        processing = meta.v2.tx_processing[0]
        processing.result.result = xdr.TransactionResult.from_xdr_bytes(
            struct.pack(">qiII", 100, 0, 0, 0))
        signer = bytes(reversed(KEY))
        processing.tx_apply_processing = transaction_meta(4, [], [[
            account_change(3), account_change(1, balance=200),
            account_change(1, flags=4, signers=[(signer, 2)]),
            account_change(1, flags=4, weight=0),
            account_change(2), account_change(0), account_change(2),
        ], [account_change(1, flags=8)]], [])
        rows = search_index.ledger_entry(meta)["account_configuration_changes"]
        self.assertEqual([r["change_index"] for r in rows], [2, 3, 0])
        self.assertTrue(all(r["address"] == StrKey.encode_ed25519_public_key(KEY) for r in rows))
        self.assertEqual(rows[0]["before"]["flags"], 0)
        self.assertEqual(rows[0]["after"]["flags"], 4)
        self.assertEqual(rows[0]["after"]["signers"], [
            {"key_xdr": "00000000" + signer.hex(), "weight": 2}])
        self.assertEqual(rows[1]["after"]["master_weight"], 0)
        self.assertEqual(rows[1]["after"]["signers"], [])
        self.assertIsNone(rows[2]["before"])

    def test_failed_operations_do_not_produce_configuration_changes(self):
        meta = change_fixture()
        meta.v2.tx_processing[0].tx_apply_processing = transaction_meta(
            4, [], [[account_change(3), account_change(1, flags=4)]], [])
        self.assertEqual(search_index.ledger_entry(meta)["account_configuration_changes"], [])
