"""Verify account references are scoped to uniquely matched transaction XDR."""

import unittest

from stellar_sdk import StrKey, xdr

from tests.ledger.test_ledger_order import ordered_fixture
from tests.test_search_index import search_index


class AccountActivityTest(unittest.TestCase):
    def test_fee_bump_and_apply_order_across_arms(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, _, hashes = ordered_fixture(version=version)
                row = search_index.ledger_entry(xdr.LedgerCloseMeta.from_xdr_bytes(
                    meta.to_xdr_bytes()))
                first = StrKey.encode_ed25519_public_key(bytes([1]) * 32)
                fee = StrKey.encode_ed25519_public_key(bytes([2]) * 32)
                self.assertEqual(row["transaction_account_addresses"], {
                    hashes[0].hex(): sorted([first, fee]), hashes[1].hex(): [first]})
                self.assertEqual(row["transaction_muxed_account_addresses"], {
                    hashes[0].hex(): [], hashes[1].hex(): []})
                self.assertEqual(row["transaction_results"][hashes[0].hex()]["code"], -5)

    def test_ambiguous_processing_hash_is_not_indexed(self):
        meta, _, hashes = ordered_fixture()
        meta.v0.tx_processing.append(meta.v0.tx_processing[0])
        row = search_index.ledger_entry(meta)
        self.assertNotIn(hashes[0].hex(), row["transaction_account_addresses"])
        self.assertIn(hashes[1].hex(), row["transaction_account_addresses"])
