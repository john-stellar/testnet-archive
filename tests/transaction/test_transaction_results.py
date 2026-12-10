"""Exercise result projections using real ordinary and fee-bump XDR unions."""
import importlib.util
import struct
import sys
import unittest
from pathlib import Path

from stellar_sdk import xdr

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from tests.ledger.test_ledger_order import ordered_fixture

spec = importlib.util.spec_from_file_location("search_index", Path(__file__).resolve().parents[2] / "tools/search-index.py")
search_index = importlib.util.module_from_spec(spec)
spec.loader.exec_module(search_index)


class TransactionResultsTest(unittest.TestCase):
    def test_recorded_results_all_metadata_versions(self):
        for version in (0, 1, 2):
            for success in (True, False):
                with self.subTest(version=version, success=success):
                    meta, _, hashes = ordered_fixture(version=version)
                    arm = getattr(meta, f"v{version}")
                    codes = xdr.TransactionResultCode
                    normal = codes.txSUCCESS if success else codes.txBAD_SEQ
                    outer = codes.txFEE_BUMP_INNER_SUCCESS if success else codes.txFEE_BUMP_INNER_FAILED
                    inner = codes.txSUCCESS if success else codes.txFAILED
                    op = struct.pack(">Iiii", 1, 0, 11, 0 if success else -1)
                    inner_payload = struct.pack(">qi", 100, inner) + op + bytes(4)
                    bump_payload = struct.pack(">qi", 200, outer) + bytes(32) + inner_payload + bytes(4)
                    normal_payload = struct.pack(">qi", 100, normal) + (op if success else b"") + bytes(4)
                    for pair, payload in zip(arm.tx_processing, (bump_payload, normal_payload)):
                        pair.result.result = xdr.TransactionResult.from_xdr_bytes(payload)
                    decoded = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
                    entry = search_index.ledger_entry(decoded)
                    self.assertEqual(entry["transaction_results"], {
                        hashes[0].hex(): {"code": outer.value, "name": outer.name,
                                          "inner": {"code": inner.value, "name": inner.name}},
                        hashes[1].hex(): {"code": normal.value, "name": normal.name},
                    })

    def test_duplicate_processing_hash_not_assigned_an_arbitrary_result(self):
        meta, _, hashes = ordered_fixture()
        meta.v0.tx_processing.append(meta.v0.tx_processing[0])
        entry = search_index.ledger_entry(meta)
        self.assertEqual(set(entry["transaction_results"]), {hashes[1].hex()})
