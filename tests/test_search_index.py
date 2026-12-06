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
        header = ledger.v0.ledger_header.header
        header.bucket_list_hash = xdr.Hash(bytes.fromhex("12" * 32))
        header.skip_list = [xdr.Hash(bytes([i]) * 32) for i in range(4)]
        header.id_pool = xdr.Uint64(2**64 - 1)
        header.total_coins = xdr.Int64(2**63 - 1)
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
            empty_fields, populated_fields = [row.pop("header_fields") for row in result["ledgers"]]
            self.assertEqual(empty_fields["bucket_list_hash"], "00" * 32)
            self.assertEqual(populated_fields, {
                "bucket_list_hash": "12" * 32,
                "skip_list": [f"{i:02x}" * 32 for i in range(4)],
                "total_coins": str(2**63 - 1), "fee_pool": "0",
                "inflation_seq": 0, "id_pool": str(2**64 - 1),
                "base_fee": 0, "base_reserve": 0, "max_tx_set_size": 0,
            })
            self.assertEqual(result["ledgers"], [
                {"sequence": 2, "transaction_hashes": [], "account_addresses": [],
                 "muxed_account_addresses": [], "contract_addresses": []},
                {"sequence": 3, "transaction_hashes": [digest.hex()], "account_addresses": [],
                 "muxed_account_addresses": [], "contract_addresses": []},
            ])
            artifact.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                search_index.build_index(artifact, manifest_path)

    def test_recent_feed_orders_captures_preserves_resets_and_bounds_rows(self):
        def index(reset, captured, first, count, tx=True):
            return {"reset_date": reset, "captured_at_utc": captured,
                    "ledgers": [{"sequence": seq, "transaction_hashes": [f"{seq:064x}"] if tx else []}
                                for seq in range(first, first + count)]}

        older = index("2026-08-14", "2026-10-02T12:00:00+00:00", 2, 12)
        newer = index("2026-05-01", "2026-10-03T12:00:00Z", 2, 2, False)
        feed = search_index.recent_feed([older, newer, older])
        self.assertEqual(len(feed["ledgers"]), 10)
        self.assertEqual(len(feed["transactions"]), 10)
        self.assertEqual([(row["reset_date"], row["sequence"]) for row in feed["ledgers"][:3]],
                         [("2026-05-01", 3), ("2026-05-01", 2), ("2026-08-14", 13)])
        self.assertEqual(feed["ledgers"][0]["transaction_count"], 0)
        self.assertEqual(feed["transactions"][0]["hash"], f"{13:064x}")
        self.assertEqual(feed["ledgers"][0]["captured_at_utc"], "2026-10-03T12:00:00.000Z")
        self.assertEqual(search_index.recent_feed([])["ledgers"], [])
        conflict = index("2026-08-14", "2026-10-04T12:00:00Z", 2, 1, False)
        with self.assertRaisesRegex(ValueError, "conflicting"):
            search_index.recent_feed([older, conflict])

    def test_typed_address_extraction(self):
        account = xdr.SCAddress.from_xdr_bytes(struct.pack(">II", 0, 0) + bytes(32))
        contract = xdr.SCAddress.from_xdr_bytes(struct.pack(">I", 1) + bytes(32))
        self.assertEqual(search_index.ledger_addresses([account, contract, account]), {
            "account_addresses": ["GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF"],
            "muxed_account_addresses": [],
            "contract_addresses": ["CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4"],
        })

    def test_muxed_identity_preserves_unsigned_ids_and_base_key(self):
        key = bytes(32)
        zero = xdr.MuxedAccount.from_xdr_bytes(struct.pack(">IQ", 256, 0) + key)
        maximum = xdr.MuxedAccount.from_xdr_bytes(
            struct.pack(">IQ", 256, 2**64 - 1) + key)
        sc_muxed = xdr.SCAddress.from_xdr_bytes(
            struct.pack(">IQ", xdr.SCAddressType.SC_ADDRESS_TYPE_MUXED_ACCOUNT.value, 1) + key)
        contract = xdr.SCAddress.from_xdr_bytes(struct.pack(">I", 1) + key)
        self.assertEqual(search_index.ledger_addresses([zero, maximum, sc_muxed, zero, contract]), {
            "account_addresses": ["GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF"],
            "muxed_account_addresses": [
                "MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB5IG",
                "MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAFNZG",
                "MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB7777777777776NSK",
            ],
            "contract_addresses": ["CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4"],
        })
