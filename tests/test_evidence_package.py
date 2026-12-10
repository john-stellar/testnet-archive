"""Evidence exports use real synthetic XDR, never asserted network history."""

import importlib.util
from importlib.metadata import version
import platform
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import testnet_backref as backref
from tests.ledger.test_ledger_sequences import batch

spec = importlib.util.spec_from_file_location("evidence_package", TOOLS / "evidence-package.py")
evidence = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evidence)


class EvidencePackageTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.artifact = self.root / "original.xdr.zst"
        self.manifest = self.root / "original.backref.json"
        self.output = self.root / "evidence.zip"
        self.artifact.write_bytes(batch(2, 3, [2, 3]))
        self.capture()

    def capture(self):
        metadata = backref.make_manifest(self.artifact, "2026-08-14",
                                         "s3://example/reset/batch", 2, 3)
        self.manifest.write_text(json.dumps(metadata), encoding="utf-8")

    def create(self):
        return evidence.create_package(self.artifact, self.manifest, self.output)

    def rewrite(self, name, data):
        with zipfile.ZipFile(self.output) as package:
            members = [(member, package.read(member)) for member in package.namelist()]
        with zipfile.ZipFile(self.output, "w") as package:
            for member, original in members:
                package.writestr(member, data if member == name else original)

    def test_deterministic_offline_round_trip(self):
        digest = self.create()
        other = self.root / "other.zip"
        self.assertEqual(digest, evidence.create_package(self.artifact, self.manifest, other))
        self.assertEqual(self.output.read_bytes(), other.read_bytes())
        with zipfile.ZipFile(self.output) as package:
            self.assertEqual(package.read(evidence.ARTIFACT), self.artifact.read_bytes())
            self.assertEqual(package.read(evidence.MANIFEST), self.manifest.read_bytes())
        report = evidence.verify_package(self.output, expected_sha256=digest)
        self.assertTrue(report["independent_package_pin_matched"])
        provenance = report["verification"]["verification_provenance"]
        self.assertEqual(report["verification"]["schema"], evidence.SCHEMA)
        self.assertEqual(provenance["algorithm"], "sha256-zstd-canonical-xdr-sequence-v1")
        self.assertEqual(provenance["verifier_version"], "1")
        self.assertEqual(provenance["software_versions"], {
            "python": platform.python_version(),
            **{name: version(name) for name in ("stellar-sdk", "xdrlib3", "zstandard")},
        })
        self.assertEqual(report["replay_verification_provenance"], provenance)
        self.assertEqual(report["verification"]["ledger_range"], {"first": 2, "last": 3})
        self.assertEqual(report["verification"]["manifest_sha256"], backref.file_digest(self.manifest))
        self.assertIn("not source or consensus authenticity", report["verification"]["scope"])
        self.assertFalse(evidence.verify_package(other)["independent_package_pin_matched"])
        with self.assertRaises(FileExistsError):
            self.create()

    def test_legacy_and_cross_version_replay(self):
        self.create()
        with zipfile.ZipFile(self.output) as package:
            report = json.loads(package.read(evidence.REPORT))

        def write_report():
            self.rewrite(evidence.REPORT,
                         (json.dumps(report, sort_keys=True, indent=2, ensure_ascii=True)
                          + "\n").encode("utf-8"))

        report["verification_provenance"]["software_versions"]["python"] = "3.10.0"
        write_report()
        replay = evidence.verify_package(self.output)
        self.assertEqual(replay["verification"]["verification_provenance"]
                         ["software_versions"]["python"], "3.10.0")
        self.assertEqual(replay["replay_verification_provenance"]
                         ["software_versions"]["python"], platform.python_version())
        report["verification_provenance"]["algorithm"] = "unrecognized"
        write_report()
        with self.assertRaisesRegex(ValueError, "provenance"):
            evidence.verify_package(self.output)
        report.pop("verification_provenance")
        report["schema"] = evidence.LEGACY_SCHEMA
        write_report()
        legacy = evidence.verify_package(self.output)
        self.assertNotIn("verification_provenance", legacy["verification"])
        self.assertIn("replay_verification_provenance", legacy)
        report["artifact_sha256"] = "0" * 64
        write_report()
        with self.assertRaisesRegex(ValueError, "reproduced report"):
            evidence.verify_package(self.output)

    def test_invalid_inputs_never_publish(self):
        self.artifact.write_bytes(batch(2, 3, [2, 2]))
        with self.assertRaises(ValueError):
            self.create()
        self.capture()
        with self.assertRaises(ValueError):
            self.create()
        self.assertFalse(self.output.exists())

    def test_corruption_and_untrusted_report(self):
        digest = self.create()
        self.rewrite(evidence.REPORT, b"{}")
        with self.assertRaisesRegex(ValueError, "independent SHA-256"):
            evidence.verify_package(self.output, expected_sha256=digest)
        with self.assertRaisesRegex(ValueError, "reproduced report"):
            evidence.verify_package(self.output)
        self.output.unlink()
        self.create()
        self.rewrite(evidence.ARTIFACT, b"invalid")
        with self.assertRaises(ValueError):
            evidence.verify_package(self.output)

    def test_extra_member_and_size_limits(self):
        with self.assertRaisesRegex(ValueError, "size limit"):
            evidence.create_package(self.artifact, self.manifest, self.output,
                                    max_artifact_bytes=1)
        self.assertFalse(self.output.exists())
        self.create()
        with self.assertRaisesRegex(ValueError, "size"):
            evidence.verify_package(self.output, max_artifact_bytes=1)
        with zipfile.ZipFile(self.output, "a") as package:
            package.writestr("../unexpected", b"no extraction")
        with self.assertRaisesRegex(ValueError, "unexpected"):
            evidence.verify_package(self.output)
        self.assertFalse((self.root.parent / "unexpected").exists())

    def test_cli(self):
        tool = str(TOOLS / "evidence-package.py")
        created = subprocess.run([sys.executable, tool, "create", str(self.artifact),
                                  str(self.manifest), str(self.output)],
                                 check=True, capture_output=True, text=True)
        digest = json.loads(created.stdout)["package_sha256"]
        verified = subprocess.run([sys.executable, tool, "verify", str(self.output),
                                   "--expected-sha256", digest],
                                  check=True, capture_output=True, text=True)
        self.assertEqual(json.loads(verified.stdout)["package_sha256"], digest)
        rejected = subprocess.run([sys.executable, tool, "verify", str(self.output),
                                   "--expected-sha256", "0" * 64],
                                  capture_output=True, text=True)
        self.assertNotEqual(rejected.returncode, 0)
