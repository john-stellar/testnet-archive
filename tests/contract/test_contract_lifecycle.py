"""Lifecycle evidence is projected from complete serialized XDR vectors."""

import struct
import unittest
from hashlib import sha256

from stellar_sdk import StrKey, xdr

from tests.contract.test_contract_storage import storage_change
from tests.contract.test_contract_deployments import KEY
from tests.test_event_order import words
from tests.ledger.test_ledger_changes import change_fixture, transaction_meta
from tests.test_search_index import search_index


def data_key(durability):
    return words(6, 1) + KEY + words(3, 99, durability)


def ttl_change(kind, digest, live_until=200):
    key = words(9) + digest
    return words(kind) + key if kind == 2 else words(kind, 2) + key + words(live_until, 0)


class ContractLifecycleTest(unittest.TestCase):
    def test_evictions_restorations_and_ttl_values(self):
        for version in (1, 2):
            with self.subTest(version=version):
                meta = change_fixture(version=version)
                arm = getattr(meta, f"v{version}")
                processing = arm.tx_processing[0]
                digest = sha256(data_key(1)).digest()
                processing.result.result = xdr.TransactionResult.from_xdr_bytes(
                    struct.pack(">qiII", 100, 0, 0, 0))
                processing.tx_apply_processing = transaction_meta(4, [], [[
                    storage_change(4, durability=1), ttl_change(3, digest, 90),
                    ttl_change(1, digest, 200), ttl_change(2, digest),
                    ttl_change(1, bytes(32), 400)]], [])
                arm.evicted_keys = [xdr.LedgerKey.from_xdr_bytes(raw) for raw in (
                    data_key(0), data_key(1), words(9) + digest, words(9) + bytes(32))]
                decoded = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
                rows = search_index.ledger_entry(decoded)["contract_lifecycle"]
                self.assertEqual([r["kind"] for r in rows], [
                    "restored_data", "ttl_updated", "ttl_removed", "evicted_data",
                    "evicted_data", "evicted_ttl"])
                self.assertEqual([r["change_index"] for r in rows], [0, 2, 3, 0, 1, 2])
                self.assertEqual([r["durability"] for r in rows[-3:]], [0, 1, 1])
                self.assertEqual((rows[1]["before"], rows[1]["after"]), (90, 200))
                self.assertEqual((rows[2]["before"], rows[2]["after"]), (None, None))
                self.assertTrue(all(r["address"] == StrKey.encode_contract(KEY) for r in rows))
                self.assertEqual(rows[1]["key_hash"], digest.hex())
                self.assertEqual(rows[1]["key_xdr"], data_key(1).hex())
                self.assertEqual(rows[1]["transaction_hash"], processing.result.transaction_hash.hash.hex())
                self.assertIsNone(rows[-1]["transaction_hash"])

    def test_failed_operation_effects_are_not_lifecycle_observations(self):
        meta = change_fixture(version=2)
        digest = sha256(data_key(1)).digest()
        processing = meta.v2.tx_processing[0]
        processing.tx_apply_processing = transaction_meta(4, [], [[
            storage_change(4, durability=1), ttl_change(4, digest)]], [])
        self.assertEqual(search_index.ledger_entry(meta)["contract_lifecycle"], [])
