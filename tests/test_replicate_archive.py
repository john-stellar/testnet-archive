"""Exercise redundant local copies and recovery without cloud credentials."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location("replicate", TOOLS / "replicate-archive.py")
replica = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replica)
pins = replica.pins
backref = pins.backref
KEY = "FFFFFFFF--0-15/FFFFFFFD--2-3.xdr.zst"


class ReplicateArchiveTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "primary"
        self.catalog = self.root / "pins.json"
        entries = []
        for reset in ("2026-05-01", "2026-08-14"):
            artifact, manifest = (self.source / p for p in pins.backup_paths(reset, KEY))
            artifact.parent.mkdir(parents=True)
            artifact.write_bytes(reset.encode())
            object_name, first, last = pins.archive.object_key(reset, KEY)
            record = backref.make_manifest(
                artifact, reset, "s3://aws-public-blockchain/" + object_name,
                first, last)
            manifest.write_text(json.dumps(record), encoding="utf-8")
            entries.append({"reset_date": reset, "key": KEY,
                            "artifact_sha256": backref.file_digest(artifact),
                            "manifest_sha256": backref.file_digest(manifest)})
        self.catalog.write_text(json.dumps({"schema": pins.SCHEMA, "entries": entries}),
                                encoding="utf-8")
        self.digest = backref.file_digest(self.catalog)

    def copy(self, source, destination):
        return replica.replicate(source, destination, self.catalog, self.digest)

    def test_two_copies_and_recovery_after_primary_loss(self):
        first, second = self.root / "first", self.root / "second"
        for destination in (first, second):
            report = self.copy(self.source, destination)
            self.assertEqual(report["failed"], 0)
            self.assertEqual(len(report["results"]), 2)
        # Simulate loss of the primary and corruption of one replica.
        import shutil
        shutil.rmtree(self.source)
        artifact = next(first.rglob("*.xdr.zst"))
        artifact.write_bytes(b"corruption")
        restored = self.root / "restored"
        with self.assertRaisesRegex(ValueError, "source failed"):
            self.copy(first, restored)
        self.assertFalse(restored.exists())
        self.assertEqual(self.copy(second, restored)["failed"], 0)
        for relative in second.rglob("*"):
            if relative.is_file():
                self.assertEqual(relative.read_bytes(),
                                 (restored / relative.relative_to(second)).read_bytes())

    def test_existing_or_nested_destination_is_never_overwritten(self):
        existing = self.root / "existing"
        existing.mkdir()
        sentinel = existing / "keep"
        sentinel.write_text("untouched")
        with self.assertRaises(FileExistsError):
            self.copy(self.source, existing)
        self.assertEqual(sentinel.read_text(), "untouched")
        with self.assertRaises(ValueError):
            self.copy(self.source, self.source / "nested")
        dangling = self.root / "dangling"
        dangling.symlink_to(self.root / "missing")
        with self.assertRaises(FileExistsError):
            self.copy(self.source, dangling)

    def test_corrupted_copy_and_io_failure_are_not_retained(self):
        dest = self.root / "candidate"
        def corrupt(incoming, outgoing, length):
            outgoing.write(b"corrupted")
        with patch.object(replica.shutil, "copyfileobj", side_effect=corrupt):
            with self.assertRaisesRegex(ValueError, "destination failed"):
                self.copy(self.source, dest)
        self.assertFalse(dest.exists())
        with patch.object(replica.shutil, "copyfileobj", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                self.copy(self.source, dest)
        self.assertFalse(dest.exists())

    def test_catalog_tampering_and_cli_failure(self):
        dest = self.root / "candidate"
        args = [sys.executable, str(TOOLS / "replicate-archive.py"),
                str(self.source), str(dest), "--pins", str(self.catalog),
                "--expected-pins-sha256", self.digest]
        result = subprocess.run(args, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["failed"], 0)
        self.catalog.write_bytes(self.catalog.read_bytes() + b" ")
        args[3] = str(self.root / "another")
        result = subprocess.run(args, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / "another").exists())
