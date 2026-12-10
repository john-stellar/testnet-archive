"""Offline cross-batch chain tests with independently hashed synthetic XDR."""

import hashlib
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
from tests.ledger.test_ledger_header_hash import HEADER, meta_record

RESET = "2026-08-14"
OTHER = "2026-09-01"


def ledger(sequence, previous, *, corrupt=False, version=0):
    header = bytearray(HEADER)
    header[4:36] = previous
    struct.pack_into(">I", header, 148, sequence)
    digest = hashlib.sha256(header).digest()
    entry = (bytes(32) if corrupt else digest) + header + bytes(4)
    return meta_record(version, entry), digest


def save(root, name, reset, first, records):
    last = first + len(records) - 1
    path = root / (name + ".xdr.zst")
    raw = struct.pack(">III", first, last, len(records)) + b"".join(records)
    path.write_bytes(zstandard.ZstdCompressor().compress(raw))
    manifest = backref.make_manifest(path, reset, "s3://example/" + path.name, first, last)
    (root / (path.name + ".backref.json")).write_text(json.dumps(manifest))


class ChainTest(unittest.TestCase):
    def test_sorted_batches_and_reset_isolation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            a, h2 = ledger(2, bytes(32))
            b, h3 = ledger(3, h2, version=1)
            c, _ = ledger(4, h3, version=2)
            save(root, "z-first", RESET, 2, [a, b])
            save(root, "a-second", RESET, 4, [c])
            d, _ = ledger(5, bytes(32))
            save(root, "other", OTHER, 5, [d])
            report = archive.audit(root, verify_hash_chain=True)
            self.assertEqual(report["failed"], 0)
            self.assertEqual(report["hash_continuity"][OTHER], [])
            self.assertEqual(report["hash_continuity"][RESET], [{
                "from_ledger": 3, "to_ledger": 4, "status": "match",
                "expected_previous_hash": h3.hex(), "actual_previous_hash": h3.hex()}])
            self.assertEqual(report["resets"][RESET]["ranges"], [[2, 4]])

    def test_boundary_mismatch_is_nonzero(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            a, _ = ledger(2, bytes(32))
            b, _ = ledger(3, bytes(32))
            save(root, "first", RESET, 2, [a])
            save(root, "second", RESET, 3, [b])
            report = archive.audit(root, verify_hash_chain=True)
            self.assertEqual(report["failed"], 1)
            self.assertEqual(report["hash_continuity"][RESET][0]["status"], "mismatch")
            cli = subprocess.run([sys.executable, str(Path(archive.__file__)), "audit",
                                  str(root), "--verify-hash-chain"],
                                 capture_output=True, text=True)
            self.assertEqual(cli.returncode, 1, cli.stderr)
            self.assertEqual(json.loads(cli.stdout)["failed"], 1)

    def test_gap_is_not_a_verified_link(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            a, h2 = ledger(2, bytes(32))
            b, _ = ledger(5, h2)
            save(root, "first", RESET, 2, [a])
            save(root, "last", RESET, 5, [b])
            report = archive.audit(root, verify_hash_chain=True)
            self.assertEqual(report["failed"], 0)
            self.assertEqual(report["hash_continuity"][RESET], [
                {"from_ledger": 2, "to_ledger": 5, "status": "gap", "missing_range": [3, 4]}])

    def test_overlapping_batches_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            a, h2 = ledger(2, bytes(32))
            b, _ = ledger(3, h2)
            save(root, "first", RESET, 2, [a, b])
            save(root, "duplicate", RESET, 3, [b])
            report = archive.audit(root, verify_hash_chain=True)
            self.assertEqual(report["failed"], 1)
            self.assertEqual(report["hash_continuity"][RESET][0]["status"], "overlap")

    def test_corrupt_header_and_internal_link_excluded(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            a, _ = ledger(2, bytes(32))
            b, _ = ledger(3, bytes(32))
            c, _ = ledger(4, bytes(32), corrupt=True)
            save(root, "broken-link", RESET, 2, [a, b])
            save(root, "broken-header", RESET, 4, [c])
            self.assertEqual(archive.audit(root)["failed"], 0)
            report = archive.audit(root, verify_hash_chain=True)
            self.assertEqual(report["failed"], 2)
            self.assertEqual(report["hash_continuity"], {})
            self.assertEqual(report["resets"], {})
            errors = [row["error"] for row in report["results"]]
            self.assertTrue(any("previous-ledger hash mismatch" in error for error in errors))
            self.assertTrue(any("header hash mismatch" in error for error in errors))
