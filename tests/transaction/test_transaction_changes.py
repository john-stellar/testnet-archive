"""Test transaction mutation previews against recorded XDR streams."""

import struct
import unittest

from stellar_sdk import xdr

from tests.ledger.test_ledger_changes import change_fixture, changes, ttl_change, TTL_KEY
from tests.test_search_index import search_index
from transaction_changes import MAX_ROWS


class TransactionChangesTest(unittest.TestCase):
    def test_all_metadata_arms_exclude_state_upgrade_and_failed_operations(self):
        for version in (0, 1, 2):
            for tx_version in range(5):
                with self.subTest(version=version, tx_version=tx_version):
                    meta = change_fixture(version=version, tx_version=tx_version)
                    arm = getattr(meta, f"v{version}")
                    first, second = [p.result.transaction_hash.hash.hex() for p in arm.tx_processing]
                    details = search_index.ledger_entry(meta)["transaction_state_changes"]
                    expected = ["fee_processing"]
                    if tx_version >= 1:
                        expected.append("transaction_before")
                    if tx_version >= 2:
                        expected.append("transaction_after")
                    if version == 2:
                        expected.append("post_transaction_fee_processing")
                    self.assertEqual(details[first]["count"], len(expected))
                    self.assertEqual([r["scope"] for r in details[first]["rows"]], expected)
                    self.assertEqual(details[first]["rows"][0]["change_index"], 1)
                    self.assertEqual(details[second], {"count": 0, "rows": []})
                    self.assertTrue(all(r["key_xdr"] == TTL_KEY.hex() for r in details[first]["rows"]))

    def test_success_preserves_repeated_operation_keys_and_positions(self):
        meta = change_fixture()
        pair = meta.v2.tx_processing[0].result
        # Valid fee-bump inner-success union, with empty operation result vector.
        pair.result = xdr.TransactionResult.from_xdr_bytes(
            struct.pack(">qi", 200, 1) + bytes(32) + struct.pack(">qiII", 100, 0, 0, 0) + bytes(4))
        detail = search_index.ledger_entry(meta)["transaction_state_changes"][pair.transaction_hash.hash.hex()]
        ops = [r for r in detail["rows"] if r["scope"] == "operation"]
        self.assertEqual([r["change_index"] for r in ops], [1, 2])
        self.assertEqual([r["operation_index"] for r in ops], [0, 0])
        self.assertEqual(detail["count"], 6)

    def test_bounded_preview_and_duplicate_hash(self):
        meta = change_fixture(version=0, tx_version=0)
        pair = meta.v0.tx_processing[0]
        pair.fee_processing = changes([ttl_change(1)] * (MAX_ROWS + 1))
        digest = pair.result.transaction_hash.hash.hex()
        detail = search_index.ledger_entry(meta)["transaction_state_changes"][digest]
        self.assertEqual(detail["count"], MAX_ROWS + 1)
        self.assertEqual(len(detail["rows"]), MAX_ROWS)
        meta.v0.tx_processing.append(pair)
        self.assertNotIn(digest, search_index.ledger_entry(meta)["transaction_state_changes"])
