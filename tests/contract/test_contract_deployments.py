"""Contract instance creation evidence comes from successful XDR change vectors."""

import struct
import unittest

from stellar_sdk import StrKey, xdr

from tests.ledger.test_ledger_changes import change_fixture, transaction_meta
from tests.test_event_order import words
from tests.test_search_index import search_index

KEY = bytes([9]) * 32
WASM = bytes([8]) * 32


def instance_change(kind, wasm=True):
    executable = words(0) + WASM if wasm else words(1)
    return (words(kind, 2, 6, 0, 1) + KEY +
            words(20, 1, 19) + executable + words(0, 0))


class ContractDeploymentsTest(unittest.TestCase):
    def test_created_instances_only_in_successful_operation_metadata(self):
        for version in (0, 1, 2):
            for tx_version in range(5):
                with self.subTest(version=version, tx_version=tx_version):
                    meta = change_fixture(version=version, tx_version=tx_version)
                    arm = getattr(meta, f"v{version}")
                    processing = arm.tx_processing[0]
                    digest = processing.result.transaction_hash.hash.hex()
                    processing.tx_apply_processing = transaction_meta(
                        tx_version, [], [[instance_change(3), instance_change(0),
                                         instance_change(1), instance_change(4)]], [])
                    decoded = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
                    self.assertEqual(search_index.ledger_entry(decoded)[
                        "transaction_contract_deployments"][digest], [])
                    processing.result.result = xdr.TransactionResult.from_xdr_bytes(
                        struct.pack(">qiII", 100, 0, 0, 0))
                    decoded = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
                    row = search_index.ledger_entry(decoded)
                    address = StrKey.encode_contract(KEY)
                    self.assertIn(address, row["contract_addresses"])
                    self.assertEqual(row["transaction_contract_deployments"][digest], [
                        {"address": address, "operation_index": 0, "change_index": 1,
                         "metadata": {"executable_type": "CONTRACT_EXECUTABLE_WASM",
                                      "wasm_sha256": WASM.hex(), "last_modified_ledger": 2}}])
                    arm.tx_processing.append(processing)
                    self.assertNotIn(digest, search_index.ledger_entry(meta)[
                        "transaction_contract_deployments"])

    def test_stellar_asset_contract_has_no_wasm_hash(self):
        meta = change_fixture(version=2, tx_version=4)
        processing = meta.v2.tx_processing[0]
        digest = processing.result.transaction_hash.hash.hex()
        processing.result.result = xdr.TransactionResult.from_xdr_bytes(
            struct.pack(">qiII", 100, 0, 0, 0))
        processing.tx_apply_processing = transaction_meta(
            4, [], [[instance_change(0, wasm=False)]], [])
        decoded = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
        row = search_index.ledger_entry(decoded)["transaction_contract_deployments"][digest][0]
        self.assertEqual(row["metadata"], {
            "executable_type": "CONTRACT_EXECUTABLE_STELLAR_ASSET",
            "wasm_sha256": None, "last_modified_ledger": 2})
