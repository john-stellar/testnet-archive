"""Test contract storage projection from real serialized ledger metadata."""

import struct
import unittest

from stellar_sdk import StrKey, xdr

from tests.test_event_order import words
from tests.ledger.test_ledger_changes import change_fixture, transaction_meta, ttl_change
from tests.contract.test_contract_deployments import instance_change, KEY
from tests.test_search_index import search_index


def storage_change(kind, owner=KEY, durability=0, value=123):
    key = words(1) + owner + words(3, 99, durability)
    if kind == 2:
        return words(kind, 6) + key
    return words(kind, 2, 6, 0) + key + words(3, value, 0)


class ContractStorageTest(unittest.TestCase):
    def test_complete_vectors_and_exact_values(self):
        for version in (0, 1, 2):
            for tx_version in range(5):
                with self.subTest(version=version, tx_version=tx_version):
                    meta = change_fixture(version=version, tx_version=tx_version)
                    arm = getattr(meta, f"v{version}")
                    processing = arm.tx_processing[0]
                    digest = processing.result.transaction_hash.hash.hex()
                    changes = [ttl_change(1)] * 101 + [
                        storage_change(3), storage_change(0), storage_change(1, value=456),
                        storage_change(2), storage_change(4, durability=1),
                        storage_change(1, owner=bytes(32)), instance_change(1)]
                    processing.tx_apply_processing = transaction_meta(tx_version, [], [changes], [])
                    self.assertEqual(search_index.ledger_entry(meta)["transaction_contract_storage"][digest], [])
                    processing.result.result = xdr.TransactionResult.from_xdr_bytes(
                        struct.pack(">qiII", 100, 0, 0, 0))
                    decoded = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
                    result = search_index.ledger_entry(decoded)
                    rows = result["transaction_contract_storage"][digest]
                    self.assertEqual([r["change_index"] for r in rows], list(range(102, 108)))
                    self.assertEqual([r["change_type"] for r in rows], [0, 1, 2, 4, 1, 1])
                    self.assertEqual(rows[0]["address"], StrKey.encode_contract(KEY))
                    self.assertEqual(rows[0]["key_xdr"], words(3, 99).hex())
                    self.assertEqual(rows[1]["value_xdr"], words(3, 456).hex())
                    self.assertIsNone(rows[2]["value_xdr"])
                    self.assertEqual(rows[3]["durability"], 1)
                    self.assertEqual(rows[4]["address"], StrKey.encode_contract(bytes(32)))
                    self.assertEqual(rows[5]["key_xdr"], words(20).hex())
                    self.assertEqual(rows[5]["durability"], 1)
                    arm.tx_processing.append(processing)
                    self.assertNotIn(digest, search_index.ledger_entry(meta)["transaction_contract_storage"])
