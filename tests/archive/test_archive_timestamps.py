"""Exercise timestamp extraction from complete synthetic ledger XDR."""
import json
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import zstandard

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import testnet_archive as archive
import testnet_backref as backref
from tests.verify.test_verify_ledger_records import record


def save_batch(root, name, reset, timestamps, *, corrupt=False):
    records = []
    for index, timestamp in enumerate(timestamps):
        raw = record(index + 2)
        # SCP closeTime is the uint64 after the transaction set hash.
        records.append(raw[:104] + struct.pack(">Q", timestamp) + raw[112:])
    if corrupt:
        records[-1] = records[-1][:-1]
    artifact = root / (name + ".xdr.zst")
    artifact.write_bytes(zstandard.ZstdCompressor().compress(
        struct.pack(">III", 2, len(records) + 1, len(records)) + b"".join(records)))
    manifest = backref.make_manifest(artifact, reset, "s3://example/" + artifact.name,
                                     2, len(records) + 1)
    (root / (artifact.name + ".backref.json")).write_text(json.dumps(manifest))


class ArchiveTimestampsTest(unittest.TestCase):
    def run_cli(self, root):
        return subprocess.run([sys.executable, str(Path(archive.__file__)), "timestamps", str(root)],
                              capture_output=True, text=True)

    def test_empty_and_multi_reset_archive(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            empty = self.run_cli(root)
            self.assertEqual(empty.returncode, 0, empty.stderr)
            self.assertIsNone(json.loads(empty.stdout)["earliest_close_time"])
            self.assertIsNone(json.loads(empty.stdout)["latest_close_time"])
            save_batch(root, "a", "2026-08-14", [200, 250])
            save_batch(root, "z", "2026-05-01", [100, 300])
            result = self.run_cli(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), {
                "schema": "stellar-testnet-archive-timestamps-v1",
                "earliest_close_time": 100, "latest_close_time": 300,
            })

    def test_single_ledger_epoch_and_corrupt_batch(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            save_batch(root, "valid", "2026-08-14", [0])
            report = archive.audit(root, include_timestamps=True)
            self.assertEqual(report["ledger_timestamps"]["earliest_close_time"], 0)
            self.assertEqual(report["ledger_timestamps"]["latest_close_time"], 0)
            self.assertEqual(report["results"][0]["first_close_time"], 0)
            self.assertEqual(report["results"][0]["last_close_time"], 0)
            self.assertGreater(report["results"][0]["size_bytes"], 0)
            save_batch(root, "bad", "2026-08-14", [999, 1000], corrupt=True)
            result = self.run_cli(root)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertIn("refusing to publish partial", result.stderr)
