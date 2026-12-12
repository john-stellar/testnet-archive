"""Offline acceptance checks for independently pinned downloaded bytes."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "tools/archive/verify-download.py"
KEY = "FFFFFFFF--0-15/FFFFFFFD--2-3.xdr.zst"
RESET = "2026-08-14"
OTHER_RESET = "2026-05-01"
ORIGINAL = b"\x28\xb5\x2f\xfd" + b"synthetic compressed fixture"
OTHER = b"\x28\xb5\x2f\xfd" + b"another reset"


def digest(data):
    return hashlib.sha256(data).hexdigest()


class DownloadPinsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.artifact = self.root / "download.xdr.zst"
        self.artifact.write_bytes(ORIGINAL)
        self.catalog = self.root / "independent-pins.json"
        self.entries = [
            {"reset_date": reset, "key": KEY,
             "artifact_sha256": digest(data), "manifest_sha256": "1" * 64}
            for reset, data in ((RESET, ORIGINAL), (OTHER_RESET, OTHER))
        ]
        self.pin = self.write_catalog()

    def write_catalog(self):
        raw = json.dumps({"schema": "stellar-testnet-archive-pins-v1",
                          "entries": self.entries}).encode()
        self.catalog.write_bytes(raw)
        return digest(raw)

    def check(self, reset=RESET, key=KEY, pin=None):
        return subprocess.run(
            [sys.executable, str(CLI), str(self.artifact),
             "--reset-date", reset, "--key", key, "--pins", str(self.catalog),
             "--expected-pins-sha256", self.pin if pin is None else pin],
            cwd=self.root, capture_output=True, text=True, check=False,
        )

    def test_matching_download(self):
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "pinned-byte-match")
        self.assertEqual(report["actual_artifact_sha256"], digest(ORIGINAL))
        self.assertEqual(report["expected_artifact_sha256"], digest(ORIGINAL))
        self.assertEqual(report["catalog_sha256"], self.pin)
        self.assertEqual(report["size_bytes"], len(ORIGINAL))
        self.assertEqual((report["reset_date"], report["key"]), (RESET, KEY))
        self.assertIn("not XDR or consensus", report["scope"])

    def test_corrupted_truncated_and_empty_downloads(self):
        for data in (ORIGINAL[:-1] + b"!", ORIGINAL[:-1], b""):
            with self.subTest(data=data):
                self.artifact.write_bytes(data)
                result = self.check()
                self.assertEqual(result.returncode, 1, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(report["status"], "failed")
                self.assertEqual(report["actual_artifact_sha256"], digest(data))

    def test_reset_isolation(self):
        result = self.check(reset=OTHER_RESET)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["expected_artifact_sha256"],
                         digest(OTHER))
        self.artifact.write_bytes(OTHER)
        self.assertEqual(self.check(reset=OTHER_RESET).returncode, 0)
        result = self.check(reset="2026-01-01")
        self.assertEqual(result.returncode, 1)
        self.assertIn("no independent pin", result.stderr)

    def test_replaced_catalog_and_download_cannot_self_authenticate(self):
        self.artifact.write_bytes(OTHER)
        self.entries[0]["artifact_sha256"] = digest(OTHER)
        self.write_catalog()
        result = self.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("independent SHA-256", result.stderr)
        self.assertFalse(result.stdout)

    def test_invalid_pin_duplicate_identity_and_missing_file(self):
        self.assertEqual(self.check(pin="invalid").returncode, 1)
        self.entries.append(self.entries[0])
        self.pin = self.write_catalog()
        result = self.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("duplicate reset", result.stderr)
        self.entries.pop()
        self.pin = self.write_catalog()
        self.artifact.unlink()
        self.assertEqual(self.check().returncode, 1)
