"""Verify typed contract activity from encoded close metadata."""

import struct
import unittest

from stellar_sdk import StrKey, xdr

from tests.ledger.test_ledger_order import ordered_fixture
from tests.test_event_order import v3
from tests.test_search_index import search_index


class ContractActivityTest(unittest.TestCase):
    def test_failed_diagnostic_reference_matches_processing_hash_in_all_arms(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, _, hashes = ordered_fixture(version=version)
                arm = getattr(meta, f"v{version}")
                key = bytes([11]) * 32
                raw = struct.pack(">III", 0, 0, 1) + key + struct.pack(">IIIII", 2, 0, 0, 3, 7)
                arm.tx_processing[0].tx_apply_processing = v3([], [raw, raw])
                meta = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
                row = search_index.ledger_entry(meta)
                address = StrKey.encode_contract(key)
                self.assertIn(address, row["contract_addresses"])
                self.assertEqual(row["transaction_contract_addresses"], {
                    hashes[0].hex(): [address], hashes[1].hex(): []})
                self.assertEqual(row["transaction_results"][hashes[0].hex()]["code"], -5)

    def test_ambiguous_hash_does_not_get_transaction_reference(self):
        meta, _, hashes = ordered_fixture()
        arm = meta.v0
        arm.tx_processing.append(arm.tx_processing[0])
        row = search_index.ledger_entry(meta)
        self.assertNotIn(hashes[0].hex(), row["transaction_contract_addresses"])
        self.assertEqual(row["transaction_contract_addresses"][hashes[1].hex()], [])
