"""Offline sequence validation of structurally valid synthetic XDR ledgers."""
import io
import json
import random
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


def ledger(sequence):
    # LedgerCloseMeta v0 with a zero-filled LedgerHeaderHistoryEntry, empty
    # classic transaction set, and empty processing, upgrades, and SCP vectors.
    # These are structurally valid records, not authentic network history.
    return bytes(184) + struct.pack(">I", sequence) + bytes(224)


def batch(first, last, sequences, suffix=b""):
    return zstandard.ZstdCompressor().compress(
        struct.pack(">III", first, last, last - first + 1)
        + b"".join(ledger(seq) for seq in sequences) + suffix
    )


class SequenceTest(unittest.TestCase):
    def test_exact_and_single_ledger_ranges(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "batch.xdr.zst"
            for first, last in ((2, 2), (2, 4), (2**32 - 1, 2**32 - 1)):
                path.write_bytes(batch(first, last, range(first, last + 1)))
                self.assertEqual(archive.verify_sequences(path, first, last),
                                 12 + 412 * (last - first + 1))

    def test_rejects_incorrect_sequences_and_extra_records(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "batch.xdr.zst"
            for sequences in ([1, 3, 4], [2, 4, 4], [2, 2, 4], [2, 4, 3],
                              [2, 3, 5], [2, 3], [2, 3, 4, 5]):
                with self.subTest(sequences=sequences):
                    path.write_bytes(batch(2, 4, sequences))
                    with self.assertRaises(ValueError):
                        archive.verify_sequences(path, 2, 4)

    def test_rejects_bad_header_unknown_arm_trailing_and_limits(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "batch.xdr.zst"
            for data in (batch(3, 4, [3, 4]),
                         batch(2, 3, [2, 3], bytes(4)),
                         zstandard.ZstdCompressor().compress(
                             struct.pack(">IIII", 2, 3, 2, 99) + bytes(412))):
                with self.subTest(data=data):
                    path.write_bytes(data)
                    with self.assertRaises(ValueError):
                        archive.verify_sequences(path, 2, 3)
            path.write_bytes(batch(2, 3, [2, 3]))
            with self.assertRaisesRegex(ValueError, "decoded data exceeds limit"):
                archive.verify_sequences(path, 2, 3, 12)

    def test_streaming_sink_is_bounded_before_writing(self):
        # Exercise both multiple compressed reads and a highly expanding frame
        # without an advertised decoded size. Only the header is validated here.
        raw = struct.pack(">III", 2, 2, 1) + random.Random(17).randbytes(256 * 1024) + bytes(2 * 1024**2)
        parameters = zstandard.ZstdCompressionParameters.from_level(
            3, window_log=16, write_content_size=0)
        compressed = zstandard.ZstdCompressor(compression_params=parameters).compress(raw)
        self.assertLessEqual(zstandard.get_frame_parameters(compressed).window_size, 64 * 1024)
        self.assertGreater(len(compressed), 1024)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "batch.xdr.zst"
            path.write_bytes(compressed)
            sink = io.BytesIO()
            self.assertEqual(archive.validate_payload(path, 2, 2, len(raw), decoded_sink=sink),
                             len(raw))
            self.assertEqual(sink.getvalue(), raw)
            limited = io.BytesIO()
            with self.assertRaisesRegex(ValueError, "decoded data exceeds limit"):
                archive.validate_payload(path, 2, 2, 512 * 1024, decoded_sink=limited)
            self.assertGreater(limited.tell(), 0)
            self.assertLessEqual(limited.tell(), 512 * 1024)

            for invalid in (compressed[:-1], compressed + compressed, compressed + b"junk"):
                path.write_bytes(invalid)
                with self.assertRaises(ValueError):
                    archive.validate_payload(path, 2, 2, len(raw), decoded_sink=io.BytesIO())

    def test_audit_excludes_byte_matching_but_invalid_batches(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            reset = "2026-08-14"
            for name, first, last, sequences in (
                ("valid.xdr.zst", 2, 3, [2, 3]),
                ("invalid.xdr.zst", 4, 5, [4, 4]),
            ):
                path = root / name
                path.write_bytes(batch(first, last, sequences))
                manifest = backref.make_manifest(path, reset, "s3://example/" + name,
                                                 first, last)
                (root / (name + ".backref.json")).write_text(json.dumps(manifest))
            self.assertEqual(archive.audit(root)["failed"], 0)
            report = archive.audit(root, verify_ledger_sequences=True)
            self.assertEqual(report["failed"], 1)
            self.assertEqual(report["resets"][reset]["ranges"], [[2, 3]])
            self.assertEqual({row["status"] for row in report["results"]},
                             {"sequence-match", "failed"})
            cli = subprocess.run([sys.executable, str(Path(archive.__file__)),
                                  "audit", str(root), "--verify-sequences"],
                                 capture_output=True, text=True)
            self.assertEqual(cli.returncode, 1)
            self.assertEqual(json.loads(cli.stdout)["failed"], 1)
