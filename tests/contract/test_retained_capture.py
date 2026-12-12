"""Network-free capture regression using serialized contract state XDR."""

import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import zstandard

from tests.contract.test_state import CONTRACT, ledger, digest, ttl_change
from tests.contract.test_storage import storage_change
from tests.contract.test_deployments import instance_change
from tools.contract.retained import capture_retained
import testnet_backref as backref


RESET = "2026-08-14"


def batch(root, first, records, reset=RESET):
    artifact = root / f"batch-{first}.xdr.zst"
    manifest = root / f"batch-{first}.backref.json"
    last = first + len(records) - 1
    artifact.write_bytes(zstandard.ZstdCompressor().compress(
        struct.pack(">III",first,last,len(records)) + b"".join(record.to_xdr_bytes() for record in records)))
    manifest.write_text(json.dumps(backref.make_manifest(artifact,reset,"s3://example/"+artifact.name,first,last)))
    return artifact,manifest


class RetainedCaptureTest(unittest.TestCase):
    def test_independent_deployment_storage_and_original_bytes(self):
        with tempfile.TemporaryDirectory() as folder, patch("tools.contract.capture.expert_get",side_effect=AssertionError("network")):
            root = Path(folder)
            first = ledger(2,bytes(32),[instance_change(0),storage_change(0,durability=1),ttl_change(0,8)])
            second = ledger(3,digest(first),[storage_change(1,durability=1,value=456)])
            source = batch(root,2,[first,second])
            output = root / "contract.zip"
            result = capture_retained(CONTRACT,RESET,output,[source])
            self.assertEqual(result["snapshot_source"],"retained-xdr")
            self.assertEqual(result["indexed_ledgers"],2)
            self.assertTrue(result["state_replay"]["complete_history"])
            self.assertEqual(len(result["deployment_observations"]),1)
            self.assertEqual(len(result["wasm_unavailable"]),1)
            with ZipFile(output) as package:
                self.assertEqual(package.read("ledgers/2/"+source[0].name),source[0].read_bytes())
                rows = json.loads(package.read("archive/storage.json"))
                self.assertEqual(len(rows),2)
                self.assertTrue(any(row["updated_ledger"] == 3 for row in rows))
                self.assertFalse(any(name.startswith("stellar-expert/") for name in package.namelist()))

    def test_wrong_reset_gap_and_bounds(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            first = ledger(2,bytes(32),[storage_change(0,durability=1)])
            fourth = ledger(4,bytes(32),[storage_change(1,durability=1,value=456)])
            a,b = batch(root,2,[first]),batch(root,4,[fourth])
            result = capture_retained(CONTRACT,RESET,root/"partial.zip",[a,b])
            self.assertEqual(result["state_replay"]["first_ledger"],4)
            self.assertFalse(result["state_replay"]["complete_history"])
            for reset,limit in (("2026-11-13",1024**3),(RESET,1)):
                output = root / "invalid.zip"
                with self.assertRaises(ValueError):
                    capture_retained(CONTRACT,reset,output,[a],max_scan_bytes=limit)
                self.assertFalse(output.exists())
