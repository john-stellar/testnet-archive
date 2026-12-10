"""Offline producer/consumer fixtures for historical record presentation."""

import hashlib
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

import zstandard
from stellar_sdk import xdr

from tests.ledger.test_ledger_order import ordered_fixture
from tests.test_search_index import search_index
from tests.verify.test_verify_ledger_records import record
import testnet_backref as backref

OLD = "2025-06-18"
NEW = "2025-08-14"
LARGE = 9007199254740993


def write_batch(folder, name, reset, records, last):
    artifact = folder / (name + ".xdr.zst")
    manifest = folder / (name + ".backref.json")
    raw = struct.pack(">III", 2, last, len(records)) + b"".join(records)
    artifact.write_bytes(zstandard.ZstdCompressor().compress(raw))
    metadata = backref.make_manifest(artifact, reset, "synthetic:" + name, 2, last)
    metadata["captured_at_utc"] = "2026-01-01T00:00:00+00:00"
    manifest.write_text(json.dumps(metadata), encoding="utf-8")
    return artifact, manifest


def fixture(folder):
    indexes = []
    expected = []
    for version in (0, 1, 2):
        meta, envelopes, order = ordered_fixture(version=version)
        arm = getattr(meta, f"v{version}")
        header = arm.ledger_header.header
        header.ledger_version = xdr.Uint32(18 + version)
        header.id_pool = xdr.Uint64(2**64 - 1)
        header.total_coins = xdr.Int64(2**63 - 1)
        header.scp_value.close_time = xdr.TimePoint.from_xdr_bytes(struct.pack(">Q", version))
        arm.tx_processing[0].result.result.fee_charged = xdr.Int64(LARGE + version)
        if version:
            arm.total_byte_size_of_live_soroban_state = xdr.Uint64(0 if version == 1 else 2**64 - 1)
        arm.ledger_header.hash = xdr.Hash(hashlib.sha256(header.to_xdr_bytes()).digest())
        records = [meta.to_xdr_bytes()]
        if version == 0:
            records.append(record(3))
        reset = NEW if version == 2 else OLD
        artifact, manifest = write_batch(folder, f"v{version}", reset, records, 1 + len(records))
        indexes.append(search_index.build_index(artifact, manifest))
        expected.append({
            "hashes": [digest.hex() for digest in order],
            "artifact_sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(),
            "ledger_hash": hashlib.sha256(header.to_xdr_bytes()).hexdigest(),
            "header_xdr": header.to_xdr(),
            "envelope_xdr": envelopes[1].to_xdr(),
            "result_xdr": arm.tx_processing[0].result.result.to_xdr(),
            "metadata_xdr": arm.tx_processing[0].tx_apply_processing.to_xdr(),
        })
    return {"indexes": indexes, "expected": expected}


class HistoricalPresentationTest(unittest.TestCase):
    def test_export_contract_from_compressed_xdr(self):
        with tempfile.TemporaryDirectory() as folder:
            data = fixture(Path(folder))
        for version, (index, expected) in enumerate(zip(data["indexes"], data["expected"])):
            with self.subTest(version=version):
                row = index["ledgers"][0]
                self.assertEqual(index["reset_date"], NEW if version == 2 else OLD)
                self.assertEqual(index["artifact_sha256"], expected["artifact_sha256"])
                self.assertEqual(row["ledger_hash"], expected["ledger_hash"])
                self.assertEqual(row["ledger_header"]["xdr"], expected["header_xdr"])
                self.assertEqual(row["transaction_hashes"], expected["hashes"])
                self.assertEqual(row["protocol_version"], 18 + version)
                self.assertEqual(row["close_time"], str(version))
                self.assertEqual(row["header_fields"]["id_pool"], str(2**64 - 1))
                self.assertEqual(row["header_fields"]["total_coins"], str(2**63 - 1))
                self.assertEqual(row["failed_transaction_count"], 2)
                self.assertEqual(row["successful_transaction_count"], 0)
                self.assertEqual(row["transaction_fees"][0]["fee_charged_stroops"], str(LARGE + version))
                self.assertEqual(row["transaction_fees"][1]["fee_charged_stroops"], "0")
                first, second = expected["hashes"]
                self.assertEqual(row["transaction_operations"][first], ["BUMP_SEQUENCE"])
                self.assertEqual(row["transaction_operations"][second], ["BUMP_SEQUENCE"] * 2)
                self.assertEqual(row["transaction_results"][first], {"code": -5, "name": "txBAD_SEQ"})
                self.assertEqual(row["transaction_xdr"][first], {
                    key: expected[key] for key in ("envelope_xdr", "result_xdr", "metadata_xdr")
                })
                self.assertEqual(row["soroban_resources"], {"state": "unsupported"} if version == 0 else {
                    "state": "available", "live_state_bytes": str(0 if version == 1 else 2**64 - 1),
                    "evicted_key_count": 0,
                })
        self.assertEqual(data["indexes"][0]["ledgers"][1]["transaction_hashes"], [])
        self.assertEqual(data["expected"][0]["hashes"], data["expected"][2]["hashes"])

    def test_corrupt_or_misordered_batches_cannot_supply_presentation_data(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            artifact, manifest = write_batch(root, "valid", OLD, [record(2), record(3)], 3)
            raw = artifact.read_bytes()
            artifact.write_bytes(bytes([raw[0] ^ 1]) + raw[1:])
            with self.assertRaisesRegex(ValueError, "digest differs"):
                search_index.build_index(artifact, manifest)
            for name, records in (("gap", [record(2), record(4)]),
                                  ("duplicate", [record(2), record(2)]),
                                  ("truncated", [record(2), record(3)[:-4]])):
                with self.subTest(name=name):
                    artifact, manifest = write_batch(root, name, OLD, records, 3)
                    # Fresh byte digest matches, but sequence/XDR checks must fail.
                    backref.verify(artifact, manifest)
                    with self.assertRaises(ValueError):
                        search_index.build_index(artifact, manifest)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--fixture":
        with tempfile.TemporaryDirectory() as folder:
            data = fixture(Path(folder))
        Path(sys.argv[2]).write_text(json.dumps(data), encoding="utf-8")
    else:
        unittest.main()
