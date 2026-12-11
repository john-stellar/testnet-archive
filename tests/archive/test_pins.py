"""Independent catalog verification without network or genuine ledger claims."""
import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(TOOLS))
import testnet_backref as backref

spec = importlib.util.spec_from_file_location("archive_pins", TOOLS / "archive/pins.py")
pins = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pins)

RESET = "2026-08-14"
KEY = "FFFFFFFF--0-15/FFFFFFFD--2-3.xdr.zst"


class ArchivePinsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "backups"
        self.catalog = Path(self.temp.name) / "pins.json"
        self.entry, self.artifact, self.manifest = self.backup(RESET)

    def backup(self, reset):
        artifact, manifest = (self.root / path for path in pins.backup_paths(reset, KEY))
        artifact.parent.mkdir(parents=True)
        artifact.write_bytes(b"synthetic export")
        source = "s3://aws-public-blockchain/" + pins.archive.PREFIX + reset + "/" + KEY
        record = backref.make_manifest(artifact, reset, source, 2, 3)
        manifest.write_text(json.dumps(record), encoding="utf-8")
        return ({"reset_date": reset, "key": KEY,
                 "artifact_sha256": backref.file_digest(artifact),
                 "manifest_sha256": backref.file_digest(manifest)}, artifact, manifest)

    def write_catalog(self, entries):
        self.catalog.write_text(json.dumps({"schema": pins.SCHEMA, "entries": entries}),
                                encoding="utf-8")
        return backref.file_digest(self.catalog)

    def test_incremental_catalog_preserves_every_prior_pin(self):
        previous_digest = self.write_catalog([self.entry])
        previous = self.catalog.with_name("previous.json")
        previous.write_bytes(self.catalog.read_bytes())
        other, _, _ = self.backup("2026-05-01")
        current_digest = self.write_catalog([other, self.entry])
        report = pins.verify_catalog(
            self.root, self.catalog, current_digest,
            previous_catalog_path=previous, previous_sha256=previous_digest,
        )
        self.assertEqual(report["failed"], 0)
        self.assertEqual(len(report["results"]), 2)
        for entries in ([other],
                        [other, {**self.entry, "artifact_sha256": "0" * 64}],
                        [other, {**self.entry, "manifest_sha256": "0" * 64}]):
            with self.subTest(entries=entries):
                digest = self.write_catalog(entries)
                with self.assertRaisesRegex(ValueError, "previously pinned"):
                    pins.verify_catalog(
                        self.root, self.catalog, digest,
                        previous_catalog_path=previous, previous_sha256=previous_digest,
                    )
        digest = self.write_catalog([other, self.entry])
        with self.assertRaisesRegex(ValueError, "supplied together"):
            pins.verify_catalog(self.root, self.catalog, digest,
                                previous_catalog_path=previous)
        with self.assertRaisesRegex(ValueError, "independent SHA-256"):
            pins.verify_catalog(self.root, self.catalog, digest,
                                previous_catalog_path=previous, previous_sha256="0" * 64)
        self.artifact.write_bytes(b"replaced export")
        report = pins.verify_catalog(
            self.root, self.catalog, digest,
            previous_catalog_path=previous, previous_sha256=previous_digest,
        )
        self.assertEqual(report["failed"], 1)

    def test_matching_catalog_and_reset_specific_entries(self):
        other, _, _ = self.backup("2026-05-01")
        digest = self.write_catalog([self.entry, other])
        report = pins.verify_catalog(self.root, self.catalog, digest)
        self.assertEqual(report["failed"], 0)
        self.assertEqual([row["status"] for row in report["results"]],
                         ["pinned-byte-match", "pinned-byte-match"])
        self.assertEqual(report["catalog_sha256"], digest)

    def test_catalog_replacement_is_rejected(self):
        digest = self.write_catalog([self.entry])
        self.catalog.write_bytes(self.catalog.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "independent SHA-256"):
            pins.verify_catalog(self.root, self.catalog, digest)

    def test_coordinated_artifact_and_manifest_rewrite_is_rejected(self):
        digest = self.write_catalog([self.entry])
        self.artifact.write_bytes(b"replaced export")
        record = json.loads(self.manifest.read_text())
        record["artifact_sha256"] = backref.file_digest(self.artifact)
        record["artifact_size_bytes"] = self.artifact.stat().st_size
        self.manifest.write_text(json.dumps(record), encoding="utf-8")
        backref.verify(self.artifact, self.manifest)
        self.assertEqual(pins.verify_catalog(self.root, self.catalog, digest)["failed"], 1)

    def test_artifact_only_rewrite_is_rejected(self):
        digest = self.write_catalog([self.entry])
        self.artifact.write_bytes(b"replaced export")
        self.assertEqual(pins.verify_catalog(self.root, self.catalog, digest)["failed"], 1)

    def test_missing_and_unpinned_backups_fail(self):
        digest = self.write_catalog([self.entry])
        self.manifest.unlink()
        self.backup("2026-05-01")
        report = pins.verify_catalog(self.root, self.catalog, digest)
        self.assertEqual(report["failed"], 2)

    def test_manifest_identity_must_match_pin_key(self):
        record = json.loads(self.manifest.read_text())
        record["reset_date"] = "2026-05-01"
        self.manifest.write_text(json.dumps(record), encoding="utf-8")
        self.entry["manifest_sha256"] = backref.file_digest(self.manifest)
        digest = self.write_catalog([self.entry])
        report = pins.verify_catalog(self.root, self.catalog, digest)
        self.assertIn("identity", report["results"][0]["error"])

    def test_invalid_catalogs_are_rejected(self):
        for entries in ([], [self.entry, self.entry],
                        [{**self.entry, "key": "../escape"}],
                        [{**self.entry, "manifest_sha256": "invalid"}]):
            with self.subTest(entries=entries):
                digest = self.write_catalog(entries)
                with self.assertRaises(ValueError):
                    pins.verify_catalog(self.root, self.catalog, digest)
        self.catalog.write_text('{"schema":"a","schema":"b","entries":[]}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            pins.verify_catalog(self.root, self.catalog, backref.file_digest(self.catalog))

    def test_symlink_is_rejected(self):
        digest = self.write_catalog([self.entry])
        target = self.root.parent / "other"
        self.artifact.rename(target)
        self.artifact.symlink_to(target)
        self.assertIn("symlink", pins.verify_catalog(self.root, self.catalog, digest)["results"][0]["error"])

    def test_cli_exit_codes(self):
        digest = self.write_catalog([self.entry])
        args = [sys.executable, str(TOOLS / "archive/pins.py"), str(self.root),
                "--pins", str(self.catalog), "--expected-pins-sha256", digest]
        result = subprocess.run(args, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["failed"], 0)
        self.artifact.unlink()
        result = subprocess.run(args, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["failed"], 1)
