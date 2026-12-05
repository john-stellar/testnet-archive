"""Exercise search index extraction against actual encoded ledger records."""

import importlib.util
import struct
import sys
import tempfile
import unittest
from pathlib import Path

import zstandard
from stellar_sdk import xdr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from test_verify_ledger_records import record
import testnet_backref as backref

spec = importlib.util.spec_from_file_location("search_index", Path(__file__).resolve().parents[1] / "tools/search-index.py")
search_index = importlib.util.module_from_spec(spec)
spec.loader.exec_module(search_index)


class SearchIndexTest(unittest.TestCase):
    def test_encoded_transaction_hash_and_empty_ledger(self):
        digest = bytes.fromhex("ab" * 32)
        # txTOO_EARLY (-2), empty result extension, empty fee changes,
        # and TransactionMeta v0 with no operation metadata.
        tx = xdr.TransactionResultMeta.from_xdr_bytes(digest + struct.pack(">qiIIII", 0, -2, 0, 0, 0, 0))
        ledger = xdr.LedgerCloseMeta.from_xdr_bytes(record(3))
        ledger.v0.tx_processing.append(tx)
        data = struct.pack(">III", 2, 3, 2) + record(2) + ledger.to_xdr_bytes()
        with tempfile.TemporaryDirectory() as folder:
            artifact = Path(folder) / "batch.xdr.zst"
            artifact.write_bytes(zstandard.ZstdCompressor().compress(data))
            manifest_path = Path(folder) / "batch.backref.json"
            # Build a manifest via the public capture helper.
            import subprocess
            subprocess.run([sys.executable, str(Path(backref.__file__)), "capture", str(artifact),
                            "--reset-date", "2026-08-14", "--source-uri", "s3://example/batch",
                            "--first-ledger", "2", "--last-ledger", "3", "--out", str(manifest_path)],
                           check=True, capture_output=True)
            result = search_index.build_index(artifact, manifest_path)
            self.assertEqual(result["reset_date"], "2026-08-14")
            self.assertEqual(result["ledgers"], [
                {"sequence": 2, "transaction_hashes": [], "account_addresses": [], "contract_addresses": []},
                {"sequence": 3, "transaction_hashes": [digest.hex()], "account_addresses": [], "contract_addresses": []},
            ])
            artifact.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                search_index.build_index(artifact, manifest_path)

    def test_typed_address_extraction(self):
        account = xdr.SCAddress.from_xdr_bytes(struct.pack(">II", 0, 0) + bytes(32))
        contract = xdr.SCAddress.from_xdr_bytes(struct.pack(">I", 1) + bytes(32))
        self.assertEqual(search_index.ledger_addresses([account, contract, account]), {
            "account_addresses": ["GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF"],
            "contract_addresses": ["CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4"],
        })
