"""Recover search records from actual compressed XDR, without network access."""

import importlib.util
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import zstandard
from stellar_sdk import xdr

from tests.verify.test_verify_ledger_records import record

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location("rebuild_search", TOOLS / "rebuild-search.py")
recovery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recovery)
backref, pins = recovery.backref, recovery.pins
KEY = "FFFFFFFF--0-15/FFFFFFFD--2-3.xdr.zst"
RESETS = ("2026-05-01", "2026-08-14")
TX = bytes.fromhex("ab" * 32)


class RebuildSearchTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "retained"
        self.catalog = self.root / "pins.json"
        self.destination = self.root / "rebuilt"
        self.entries = []
        for reset in RESETS:
            self.backup(reset)
        self.digest = self.pin()

    def paths(self, reset):
        return tuple(self.source / p for p in pins.backup_paths(reset, KEY))

    def backup(self, reset, *, wrong_sequence=False):
        artifact, manifest = self.paths(reset)
        artifact.parent.mkdir(parents=True, exist_ok=True)
        ledger = xdr.LedgerCloseMeta.from_xdr_bytes(record(4 if wrong_sequence else 3))
        tx = xdr.TransactionResultMeta.from_xdr_bytes(
            TX + struct.pack(">qiIIII", 0, -2, 0, 0, 0, 0))
        ledger.v0.tx_processing.append(tx)
        payload = struct.pack(">III", 2, 3, 2) + record(2) + ledger.to_xdr_bytes()
        artifact.write_bytes(zstandard.ZstdCompressor().compress(payload))
        object_name, first, last = recovery.archive.object_key(reset, KEY)
        metadata = backref.make_manifest(artifact, reset, "s3://aws-public-blockchain/" +
                                         object_name, first, last)
        manifest.write_text(json.dumps(metadata), encoding="utf-8")
        self.entries = [entry for entry in self.entries if entry["reset_date"] != reset]
        self.entries.append({"reset_date": reset, "key": KEY,
                             "artifact_sha256": backref.file_digest(artifact),
                             "manifest_sha256": backref.file_digest(manifest)})

    def pin(self):
        self.catalog.write_text(json.dumps({"schema": pins.SCHEMA, "entries": self.entries}),
                                encoding="utf-8")
        return backref.file_digest(self.catalog)

    def rebuild(self, **kwargs):
        return recovery.rebuild(self.source, self.destination, self.catalog, self.digest, **kwargs)

    def snapshot(self):
        return {p.relative_to(self.source): p.read_bytes()
                for p in self.source.rglob("*") if p.is_file()}

    def assert_no_candidate(self):
        self.assertFalse(self.destination.exists())
        self.assertEqual(list(self.root.glob(".rebuilt.*")), [])

    def test_rebuild_after_index_loss_preserves_reset_and_original_bytes(self):
        before = self.snapshot()
        with patch.object(recovery.archive, "request", side_effect=AssertionError("network")):
            report = self.rebuild()
            self.assertEqual(report["batch_count"], 2)
            self.assertEqual(report["ledger_occurrences"], 4)
            first = {p.relative_to(self.destination): p.read_bytes()
                     for p in self.destination.rglob("*") if p.is_file()}
            self.assertEqual(json.loads(first[Path("rebuild.json")]), report)
            for row, reset in zip(report["indexes"], RESETS):
                path = self.destination / row["index"]
                index = json.loads(path.read_text())
                self.assertEqual(index, recovery.search.build_index(*self.paths(reset)))
                self.assertEqual(index["reset_date"], reset)
                self.assertEqual(index["ledgers"][0]["transaction_hashes"], [])
                self.assertEqual(index["ledgers"][1]["transaction_hashes"], [TX.hex()])
                self.assertEqual(row["index_sha256"], backref.file_digest(path))
                self.assertEqual(row["manifest_sha256"], backref.file_digest(self.paths(reset)[1]))
            shutil.rmtree(self.destination)
            self.assertEqual(self.rebuild(), report)
            self.assertEqual({p.relative_to(self.destination): p.read_bytes()
                              for p in self.destination.rglob("*") if p.is_file()}, first)
        self.assertEqual(self.snapshot(), before)

    def test_late_corruption_missing_export_and_wrong_sequence_fail_closed(self):
        artifact, _ = self.paths(RESETS[-1])
        original = artifact.read_bytes()
        artifact.write_bytes(b"corruption")
        with self.assertRaises(ValueError):
            self.rebuild()
        self.assert_no_candidate()
        artifact.unlink()
        with self.assertRaises(ValueError):
            self.rebuild()
        self.assert_no_candidate()
        artifact.write_bytes(original)
        self.backup(RESETS[-1], wrong_sequence=True)
        self.digest = self.pin()
        with self.assertRaises(ValueError):
            self.rebuild()
        self.assert_no_candidate()

    def test_scope_limits_and_existing_destination(self):
        for kwargs in ({"max_compressed_bytes": 1}, {"max_decoded_bytes": 1},
                       {"max_decoded_bytes": 0}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.rebuild(**kwargs)
            self.assert_no_candidate()
        self.catalog.write_bytes(self.catalog.read_bytes() + b" ")
        with self.assertRaises(ValueError):
            self.rebuild()
        self.assert_no_candidate()
        self.digest = self.pin()
        self.destination.mkdir()
        sentinel = self.destination / "existing"
        sentinel.write_text("keep")
        with self.assertRaises(FileExistsError):
            self.rebuild()
        self.assertEqual(sentinel.read_text(), "keep")
        with self.assertRaises(ValueError):
            recovery.rebuild(self.source, self.source / "nested", self.catalog, self.digest)

    def test_manifest_identity_and_write_failure(self):
        _, manifest = self.paths(RESETS[-1])
        metadata = json.loads(manifest.read_text())
        metadata["reset_date"] = RESETS[0]
        manifest.write_text(json.dumps(metadata))
        self.entries[-1]["manifest_sha256"] = backref.file_digest(manifest)
        self.digest = self.pin()
        with self.assertRaisesRegex(ValueError, "identity"):
            self.rebuild()
        self.assert_no_candidate()
        self.backup(RESETS[-1])
        self.digest = self.pin()
        with patch.object(recovery, "write_json", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.rebuild()
        self.assert_no_candidate()

    def test_cli_and_unpinned_files_not_included(self):
        self.backup("2026-11-13")
        # The independently retained pin catalog is deliberately unchanged.
        result = subprocess.run([sys.executable, str(TOOLS / "rebuild-search.py"),
                                 str(self.source), str(self.destination), "--pins",
                                 str(self.catalog), "--expected-pins-sha256", self.digest],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["batch_count"], 2)
        self.assertFalse((self.destination / "2026-11-13").exists())
