"""Offline tests: python3 -m unittest discover -s tests -v"""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import testnet_backref as backref  # noqa: E402


class TestBackref(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "batch.xdr.zst"
        self.path.write_bytes(b"fixture only, not valid Stellar XDR")
        self.manifest = Path(self.temp.name) / "reference.json"
        self.record = backref.make_manifest(self.path, "2026-08-14", "s3://example/testnet/2026-08-14/batch.xdr.zst", 2, 63)
        self.manifest.write_text(json.dumps(self.record), encoding="utf-8")

    def test_same_bytes_verify(self):
        self.assertEqual(backref.verify(self.path, self.manifest)["artifact_sha256"], backref.file_digest(self.path))

    def test_mutation_rejected(self):
        self.path.write_bytes(self.path.read_bytes() + b"x")
        with self.assertRaises(ValueError):
            backref.verify(self.path, self.manifest)

    def test_independent_digest_mismatch_rejected(self):
        with self.assertRaises(ValueError):
            backref.verify(self.path, self.manifest, "0" * 64)

    def test_invalid_dates_and_ledger_ranges(self):
        for date in ("2026-02-30", "today", "2026-8-14"):
            with self.assertRaises(ValueError):
                backref.make_manifest(self.path, date, "source", 2, 3)
        for first, last in ((1, 2), (10, 9)):
            with self.assertRaises(ValueError):
                backref.make_manifest(self.path, "2026-08-14", "source", first, last)

    def test_wrong_network_rejected(self):
        self.record["network_id"] = "0" * 64
        self.manifest.write_text(json.dumps(self.record), encoding="utf-8")
        with self.assertRaises(ValueError):
            backref.verify(self.path, self.manifest)

    def test_digest_without_matching_bytes_rejected(self):
        self.record["artifact_sha256"] = "0" * 64
        self.manifest.write_text(json.dumps(self.record), encoding="utf-8")
        with self.assertRaises(ValueError):
            backref.verify(self.path, self.manifest)

    def test_manifest_pin_detects_metadata_changes(self):
        pin = hashlib.sha256(self.manifest.read_bytes()).hexdigest()
        self.assertEqual(backref.verify(self.path, self.manifest,
                                       expected_manifest_sha256=pin), self.record)
        self.record["reset_date"] = "2026-08-15"
        self.manifest.write_text(json.dumps(self.record), encoding="utf-8")
        # Artifact hash alone cannot detect changed metadata.
        backref.verify(self.path, self.manifest, self.record["artifact_sha256"])
        with self.assertRaisesRegex(ValueError, "independent manifest SHA-256"):
            backref.verify(self.path, self.manifest, expected_manifest_sha256=pin)

    def test_duplicate_json_keys_rejected(self):
        raw = self.manifest.read_text(encoding="utf-8")
        self.manifest.write_text('{"reset_date":"2026-08-14",' + raw[1:],
                                 encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            backref.verify(self.path, self.manifest)

    def test_invalid_metadata_rejected(self):
        for field, value in (
            ("artifact_size_bytes", float(self.record["artifact_size_bytes"])),
            ("artifact_size_bytes", True),
            ("artifact_name", ""),
            ("captured_at_utc", "2026-08-14T10:00:00"),
            ("captured_at_utc", "2026-08-14T10:00:00+01:00"),
            ("verification_scope", "consensus verified"),
            ("ledger_range", {"first": 2, "last": 2**32}),
            ("ledger_range", {"first": True, "last": 63}),
        ):
            with self.subTest(field=field, value=value):
                bad = dict(self.record, **{field: value})
                self.manifest.write_text(json.dumps(bad), encoding="utf-8")
                with self.assertRaises(ValueError):
                    backref.verify(self.path, self.manifest)

    def test_capture_rejects_noninteger_and_overflow_ledgers(self):
        for first, last in ((2.0, 63), (2, 2**32), (True, 63)):
            with self.subTest(first=first, last=last):
                with self.assertRaises(ValueError):
                    backref.make_manifest(self.path, "2026-08-14", "source", first, last)

    def test_nonregular_artifact_rejected(self):
        with self.assertRaises(ValueError):
            backref.verify(self.path.parent, self.manifest)

    def test_same_size_mutation_rejected(self):
        self.path.write_bytes(b"x" * self.record["artifact_size_bytes"])
        with self.assertRaisesRegex(ValueError, "artifact digest"):
            backref.verify(self.path, self.manifest)

    def test_cli_capture_verify_and_no_overwrite(self):
        script = Path(backref.__file__)
        output = self.path.parent / "new.json"
        capture = [sys.executable, str(script), "capture", str(self.path),
                   "--reset-date", "2026-08-14", "--source-uri", "s3://example/batch",
                   "--first-ledger", "2", "--last-ledger", "63", "--out", str(output)]
        result = subprocess.run(capture, capture_output=True, text=True, check=True)
        pin = hashlib.sha256(output.read_bytes()).hexdigest()
        self.assertIn("Manifest SHA-256: " + pin, result.stdout)
        verification = subprocess.run(
            [sys.executable, str(script), "verify", str(self.path),
             "--manifest", str(output), "--expected-manifest-sha256", pin],
            capture_output=True, text=True, check=True)
        self.assertIn("Byte integrity OK", verification.stdout)
        self.assertNotIn("not independently pinned", verification.stdout)
        self.assertNotEqual(subprocess.run(capture, capture_output=True).returncode, 0)
        self.assertEqual(hashlib.sha256(output.read_bytes()).hexdigest(), pin)


if __name__ == "__main__":
    unittest.main()
