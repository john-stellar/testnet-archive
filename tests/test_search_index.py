"""Exercise search index extraction against actual encoded ledger records."""

import importlib.util
import struct
import sys
import tempfile
import unittest
from pathlib import Path

import zstandard
from stellar_sdk import StrKey, xdr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from test_verify_ledger_records import record
from test_ledger_header_hash import ENTRY, meta_record
from test_ledger_order import ordered_fixture, processing, transaction
from ledger_order import envelope_hash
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
        ledger.v0.ledger_header.header.scp_value.close_time = xdr.TimePoint.from_xdr_bytes(
            struct.pack(">Q", 1786665600))
        ledger.v0.ledger_header.header.scp_value.tx_set_hash = xdr.Hash(bytes.fromhex("12" * 32))
        ledger.v0.ledger_header.header.tx_set_result_hash = xdr.Hash(bytes.fromhex("34" * 32))
        ledger.v0.ledger_header.header.ledger_version = xdr.Uint32(18)
        ledger.v0.ledger_header.header.base_fee = xdr.Uint32(100)
        ledger.v0.ledger_header.header.base_reserve = xdr.Uint32(5000000)
        ledger.v0.ledger_header.header.max_tx_set_size = xdr.Uint32(4294967295)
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
                {"sequence": 2, "close_time": "0", "protocol_version": 0, "tx_set_hash": "00" * 32, "tx_set_result_hash": "00" * 32,
                 "soroban_resources": {"state": "unsupported"},
                 "base_fee": 0, "base_reserve": 0, "max_tx_set_size": 0,
                 "transaction_hashes": [], "transaction_fees": [], "account_addresses": [],
                 "account_lifecycle": [],
                 "muxed_account_addresses": [], "contract_addresses": []},
                {"sequence": 3, "close_time": "1786665600", "protocol_version": 18, "tx_set_hash": "12" * 32, "tx_set_result_hash": "34" * 32,
                 "soroban_resources": {"state": "unsupported"},
                 "base_fee": 100, "base_reserve": 5000000, "max_tx_set_size": 4294967295,
                 "transaction_results": {digest.hex(): {"code": -2, "name": "txTOO_EARLY"}},
                 "transaction_contract_deployments": {digest.hex(): []},
                 "transaction_contract_storage": {digest.hex(): []},
                 "transaction_diagnostic_availability": {digest.hex(): {"state": "unsupported", "count": None}},
                 "transaction_state_changes": {digest.hex(): {"count": 0, "rows": []}},
                 "transaction_xdr": {digest.hex(): {"envelope_xdr": None,
                     "result_xdr": tx.result.result.to_xdr(),
                     "metadata_xdr": tx.tx_apply_processing.to_xdr()}},
                 "transaction_hashes": [digest.hex()], "account_addresses": [],
                 "account_lifecycle": [],
                 "transaction_fees": [{"fee_bid_stroops": None, "fee_charged_stroops": "0"}],
                 "muxed_account_addresses": [], "contract_addresses": []},
            ])
            artifact.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                search_index.build_index(artifact, manifest_path)

    def test_header_commitments_are_extracted_from_all_supported_metadata_arms(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                ledger = xdr.LedgerCloseMeta.from_xdr_bytes(meta_record(version, ENTRY))
                getattr(ledger, f"v{version}").ledger_header.header.ledger_version = xdr.Uint32(18 + version)
                ledger = xdr.LedgerCloseMeta.from_xdr_bytes(ledger.to_xdr_bytes())
                entry = search_index.ledger_entry(ledger)
                self.assertEqual(entry["sequence"], 42)
                self.assertEqual(entry["protocol_version"], 18 + version)
                self.assertEqual(entry["tx_set_hash"], "22" * 32)
                self.assertEqual(entry["tx_set_result_hash"], "33" * 32)
                self.assertEqual(entry["base_fee"], 100)
                self.assertEqual(entry["base_reserve"], 5000000)
                self.assertEqual(entry["max_tx_set_size"], 1000)
                self.assertEqual(entry["transaction_hashes"], [])

    def test_transaction_sources_match_result_hashes_across_metadata_arms(self):
        account = StrKey.encode_ed25519_public_key(bytes([1]) * 32)
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, envelopes, order = ordered_fixture(version=version)
                entry = search_index.ledger_entry(meta)
                self.assertEqual(entry["transaction_hashes"], [digest.hex() for digest in order])
                self.assertEqual(entry["transaction_sources"], {
                    order[0].hex(): {"source_account": account, "sequence_number": "21"},
                    order[1].hex(): {"source_account": account, "sequence_number": "11"},
                })

    def test_legacy_and_muxed_sources_preserve_exact_sequence(self):
        maximum = 2**63 - 1
        modern = transaction(10, 1).to_xdr_object()
        modern.v1.tx.seq_num = xdr.SequenceNumber(xdr.Int64(maximum))
        legacy = xdr.TransactionEnvelope.from_xdr_bytes(
            struct.pack(">i", 0) + modern.v1.tx.to_xdr_bytes()[4:] + bytes(4))
        account = StrKey.encode_ed25519_public_key(bytes([1]) * 32)
        self.assertEqual(search_index.transaction_source(legacy),
                         {"source_account": account, "sequence_number": str(maximum)})
        raw = struct.pack(">IQ", 256, 2**64 - 1) + bytes(32)
        modern.v1.tx.source_account = xdr.MuxedAccount.from_xdr_bytes(raw)
        digest = envelope_hash(modern)
        meta = xdr.LedgerCloseMeta.from_xdr_bytes(record(2))
        meta.v0.tx_set.txs = [modern]
        meta.v0.tx_processing = [processing(digest)]
        self.assertEqual(search_index.ledger_entry(meta)["transaction_sources"][digest.hex()],
                         {"source_account": StrKey.encode_med25519_public_key(bytes(32) + raw[4:12]),
                          "sequence_number": str(maximum)})

    def test_transaction_fees_follow_processing_hashes_across_metadata_arms(self):
        from ledger_order import envelope_hash
        from test_ledger_order import ordered_fixture, processing, transaction

        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, envelopes, _ = ordered_fixture(version=version)
                arm = getattr(meta, f"v{version}")
                arm.tx_processing[0].result.result.fee_charged = xdr.Int64(9007199254740993)
                entry = search_index.ledger_entry(meta)
                self.assertEqual(entry["transaction_hashes"],
                                 [envelope_hash(env).hex() for env in reversed(envelopes)])
                self.assertEqual(entry["transaction_fees"], [
                    {"fee_bid_stroops": str(envelopes[1].fee_bump.tx.fee.int64),
                     "fee_charged_stroops": "9007199254740993"},
                    {"fee_bid_stroops": str(envelopes[0].v1.tx.fee.uint32),
                     "fee_charged_stroops": "0"},
                ])

        meta = xdr.LedgerCloseMeta.from_xdr_bytes(record(2))
        modern = transaction(10, 2).to_xdr_object()
        legacy = xdr.TransactionEnvelope.from_xdr_bytes(
            struct.pack(">i", 0) + modern.v1.tx.to_xdr_bytes()[4:] + bytes(4))
        meta.v0.tx_set.txs = [legacy]
        meta.v0.tx_processing = [processing(envelope_hash(legacy))]
        self.assertEqual(search_index.ledger_entry(meta)["transaction_fees"], [
            {"fee_bid_stroops": str(legacy.v0.tx.fee.uint32), "fee_charged_stroops": "0"}])
        meta.v0.tx_set.txs.append(legacy)
        self.assertIsNone(search_index.ledger_entry(meta)["transaction_fees"][0]["fee_bid_stroops"])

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
