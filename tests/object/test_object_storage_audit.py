"""Offline integrity audit regressions for local and S3-compatible objects."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(TOOLS))
from object_storage import LocalObjectStorage, ObjectInfo, COPY_BUFFER

spec = importlib.util.spec_from_file_location(
    "object_audit", TOOLS / "object/object-storage-audit.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class ObjectAuditTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.root = root / "objects"
        self.root.mkdir()
        self.store = LocalObjectStorage(self.root)
        self.catalog = root / "pins.json"
        reset, key = "2026-08-14", "FFFFFFFF--0-15/FFFFFFFD--2-3.xdr.zst"
        self.artifact, self.manifest = [
            p.as_posix() for p in audit.pins.backup_paths(reset, key)]
        data = b"a" * (COPY_BUFFER + 1)
        self.store.put(self.artifact, io.BytesIO(data))
        self.store.put(self.manifest, io.BytesIO(b"manifest"))
        self.catalog.write_text(json.dumps({
            "schema": audit.pins.SCHEMA,
            "entries": [{"reset_date": reset, "key": key,
                         "artifact_sha256": hashlib.sha256(data).hexdigest(),
                         "manifest_sha256": hashlib.sha256(b"manifest").hexdigest()}]
        }), encoding="utf-8")
        self.digest = hashlib.sha256(self.catalog.read_bytes()).hexdigest()

    def run_audit(self):
        return audit.audit_objects(self.store, self.catalog, self.digest)

    def test_reads_all_bytes_without_writes(self):
        with patch.object(self.store, "put", side_effect=AssertionError("write")):
            report = self.run_audit()
        self.assertEqual(report["failed"], 0)
        self.assertEqual(report["expected_objects"], 2)
        self.assertEqual(len(report["results"]), 2)

    def test_same_length_corruption_and_unpinned_object(self):
        (self.root / self.artifact).write_bytes(b"b" * (COPY_BUFFER + 1))
        self.store.put("unlisted", io.BytesIO(b"x"))
        report = self.run_audit()
        self.assertEqual(report["failed"], 2)
        self.assertTrue(any("SHA-256" in row.get("error", "")
                            for row in report["results"]))

    def test_missing_and_truncated_stream(self):
        (self.root / self.manifest).unlink()
        with patch.object(self.store, "open", return_value=io.BytesIO(b"x")):
            self.assertEqual(self.run_audit()["failed"], 2)

    def test_duplicate_listing_fails(self):
        entries = list(self.store.list())
        with patch.object(self.store, "list", return_value=iter(entries + entries)):
            self.assertEqual(self.run_audit()["failed"], 2)

    def test_listing_failure_and_untrusted_catalog(self):
        def partial():
            yield ObjectInfo(self.artifact, COPY_BUFFER + 1)
            raise OSError("listing interrupted")
        with patch.object(self.store, "list", return_value=partial()):
            with self.assertRaises(OSError):
                self.run_audit()
        with self.assertRaises(ValueError):
            audit.audit_objects(self.store, self.catalog, "0" * 64)

    def test_cli_exit_status(self):
        args = [sys.executable, str(TOOLS / "object/object-storage-audit.py"),
                "--local-root", str(self.root), "--pins", str(self.catalog),
                "--expected-pins-sha256", self.digest]
        self.assertEqual(subprocess.run(args, capture_output=True).returncode, 0)
        (self.root / self.manifest).unlink()
        result = subprocess.run(args, capture_output=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["failed"], 1)


if __name__ == "__main__":
    unittest.main()
