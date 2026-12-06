"""Contract instance creation evidence comes from successful XDR change vectors."""

import struct
import unittest

from stellar_sdk import StrKey, xdr

from test_ledger_changes import change_fixture, transaction_meta
from test_event_order import words
from test_search_index import search_index

KEY = bytes([9]) * 32
WASM = bytes([8]) * 32


def instance_change(kind):
    return (words(kind, 2, 6, 0, 1) + KEY +
            words(20, 1, 19, 0) + WASM + words(0, 0))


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
                        {"address": address, "operation_index": 0, "change_index": 1}])
                    arm.tx_processing.append(processing)
                    self.assertNotIn(digest, search_index.ledger_entry(meta)[
                        "transaction_contract_deployments"])
