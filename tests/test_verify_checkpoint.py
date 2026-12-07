"""Synthetic checkpoint chains: no network access or purported real trust pins."""

import hashlib
import json
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import zstandard

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import testnet_backref as backref
import verify_checkpoint as verifier

RESET = "2026-08-14"


def ledger(sequence, previous):
    # Hand-encoded v0 header and empty transaction/processing vectors.
    header = bytes(4) + previous + bytes(112) + struct.pack(">I", sequence) + bytes(172)
    digest = hashlib.sha256(header).digest()
    return bytes(4) + digest + header + bytes(52), digest


class CheckpointTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.records = {}
        self.hashes = {}
        parent = bytes(32)
        for seq in range(60, 65):
            self.records[seq], parent = ledger(seq, parent)
            self.hashes[seq] = parent

    def batch(self, first, last, *, records=None, reset=RESET, suffix=b""):
        artifact = self.root / f"{first}-{last}.xdr.zst"
        data = struct.pack(">III", first, last, last - first + 1)
        if records is None:
            records = [self.records[seq] for seq in range(first, last + 1)]
        artifact.write_bytes(zstandard.ZstdCompressor().compress(data + b"".join(records) + suffix))
        manifest = artifact.with_name(artifact.name + ".backref.json")
        manifest.write_text(json.dumps(backref.make_manifest(artifact, reset, "s3://example/batch", first, last)))
        return manifest

    def verify(self, manifests, pin=None, first=61, checkpoint=63, **kwargs):
        return verifier.verify_checkpoint(manifests, RESET, first, checkpoint,
                                          pin if pin is not None else self.hashes[checkpoint].hex(),
                                          **kwargs)

    def test_partial_boundary_batches_and_exact_scope(self):
        manifests = [self.batch(60, 61), self.batch(62, 64)]
        result = self.verify(manifests)
        self.assertEqual(result["verified_header_count"], 3)
        self.assertEqual(result["first_ledger"], 61)
        self.assertEqual(result["checkpoint_ledger"], 63)
        self.assertEqual(result["checkpoint_hash"], self.hashes[63].hex())
        self.assertEqual(result["verification_provenance"]["algorithm"],
                         "sha256-zstd-canonical-xdr-header-chain-checkpoint-v1")

    def test_wrong_pin_and_self_consistent_fork(self):
        manifests = [self.batch(60, 61), self.batch(62, 64)]
        with self.assertRaisesRegex(ValueError, "checkpoint hash mismatch"):
            self.verify(manifests, pin="00" * 32)
        fork62, hash62 = ledger(62, self.hashes[61])
        # A different self-consistent 63 header with the correct predecessor
        # but changed ledgerVersion still cannot match the external pin.
        fork63 = bytearray(self.records[63])
        fork63[39] = 1
        fork63[4:36] = hashlib.sha256(fork63[36:360]).digest()
        with self.assertRaisesRegex(ValueError, "checkpoint hash mismatch"):
            self.verify([manifests[0], self.batch(62, 63, records=[fork62, bytes(fork63)])])

    def test_cross_batch_link_and_header_integrity(self):
        first = self.batch(60, 61)
        wrong62, h62 = ledger(62, bytes(32))
        wrong63, h63 = ledger(63, h62)
        second = self.batch(62, 63, records=[wrong62, wrong63])
        with self.assertRaisesRegex(ValueError, "previous ledger hash mismatch"):
            self.verify([first, second], pin=h63.hex())
        corrupted = bytearray(self.records[62])
        corrupted[4] ^= 1
        second = self.batch(62, 63, records=[bytes(corrupted), self.records[63]])
        with self.assertRaisesRegex(ValueError, "header hash mismatch"):
            self.verify([first, second])

    def test_missing_overlap_order_and_reset(self):
        first = self.batch(60, 61)
        last = self.batch(62, 63)
        for manifests in ([], [first], [last, first], [first, first],
                          [first, self.batch(63, 64)], [first, self.batch(61, 63)]):
            with self.subTest(manifests=manifests), self.assertRaises(ValueError):
                self.verify(manifests)
        with self.assertRaisesRegex(ValueError, "reset"):
            self.verify([first, self.batch(62, 63, reset="2026-05-12")])
        with self.assertRaisesRegex(ValueError, "unexpected batch"):
            self.verify([first, self.batch(62, 63), self.batch(64, 64)])

    def test_invalid_xdr_after_checkpoint_and_limit(self):
        first = self.batch(60, 61)
        second = self.batch(62, 64, suffix=bytes(4))
        with self.assertRaisesRegex(ValueError, "trailing XDR"):
            self.verify([first, second])
        second = self.batch(62, 64)
        with self.assertRaisesRegex(ValueError, "decoded data exceeds limit"):
            self.verify([first, second], max_decoded_bytes=12)
        with self.assertRaisesRegex(ValueError, "invalid SHA-256"):
            self.verify([first, second], pin="invalid")

    def test_cli_exit_status(self):
        manifests = [self.batch(60, 61), self.batch(62, 63)]
        command = [sys.executable, verifier.__file__, "--reset-date", RESET,
                   "--first-ledger", "61", "--checkpoint-ledger", "63", "--checkpoint-hash"]
        for pin, expected in ((self.hashes[63].hex(), 0), ("00" * 32, 1)):
            result = subprocess.run(command + [pin, *map(str, manifests)], capture_output=True, text=True)
            self.assertEqual(result.returncode, expected, result.stderr)
            if expected == 0:
                self.assertEqual(json.loads(result.stdout)["verified_header_count"], 3)
            else:
                self.assertEqual(result.stdout, "")
