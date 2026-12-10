"""Network-free record integrity tests using complete synthetic XDR records."""
import mmap
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import zstandard

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from verify_ledger_records import verify_batch, verify_records


def record(seq):
    # LedgerCloseMeta v0 with empty transaction and processing vectors.
    # The zero-valued header is structurally valid, not a consensus proof.
    return (bytes(4 + 32 + 4 + 32 + 32 + 8 + 4 + 4 + 32 + 32)
            + struct.pack(">I", seq)
            + bytes(8 + 8 + 4 + 8 + 4 + 4 + 4 + 128 + 4 + 4 + 32 + 4 + 4 + 4 + 4))


def batch(*records, count=3):
    return struct.pack(">III", 2, 4, count) + b"".join(records)


class LedgerRecordTest(unittest.TestCase):
    def test_complete_batch(self):
        self.assertEqual(verify_records(batch(record(2), record(3), record(4)), 2, 4), 3)

    def test_missing_record(self):
        with self.assertRaisesRegex(ValueError, "missing ledger record"):
            verify_records(batch(record(2), record(3)), 2, 4)
        with self.assertRaisesRegex(ValueError, "missing or extra"):
            verify_records(batch(record(2), record(3), count=2), 2, 4)

    def test_duplicate_and_out_of_order(self):
        with self.assertRaisesRegex(ValueError, "duplicated ledger record: 2"):
            verify_records(batch(record(2), record(2), record(4)), 2, 4)
        with self.assertRaisesRegex(ValueError, "out of sequence"):
            verify_records(batch(record(2), record(4), record(3)), 2, 4)
        with self.assertRaisesRegex(ValueError, "outside expected range"):
            verify_records(batch(record(2), record(3), record(5)), 2, 4)

    def test_malformed_and_extra_records(self):
        for payload in (record(4)[:-1], struct.pack(">I", 99)):
            with self.subTest(payload=payload), self.assertRaisesRegex(ValueError, "malformed ledger record 3"):
                verify_records(batch(record(2), record(3), payload), 2, 4)
        with self.assertRaisesRegex(ValueError, "trailing bytes or extra"):
            verify_records(batch(record(2), record(3), record(4), record(4)), 2, 4)

    def test_standalone_verifier_maps_bounded_temporary_file(self):
        raw = batch(record(2), record(3), record(4))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "batch.xdr.zst"
            # No declared content size: the streaming limit must still apply.
            path.write_bytes(zstandard.ZstdCompressor(write_content_size=False).compress(raw))
            decoded = tempfile.TemporaryFile(dir=folder)
            with patch("testnet_archive.tempfile.TemporaryFile", return_value=decoded):
                with patch("verify_ledger_records.verify_records", wraps=verify_records) as verify:
                    self.assertEqual(verify_batch(path, 2, 4, len(raw)), 3)
                    verify.assert_called_once()
                    mapping = verify.call_args.args[0]
                    self.assertIsInstance(mapping, mmap.mmap)
                    self.assertTrue(mapping.closed)
            self.assertTrue(decoded.closed)

            for payload, limit in ((raw, len(raw) - 1),
                                   (batch(record(2), record(2), record(4)), len(raw))):
                with self.subTest(limit=limit):
                    path.write_bytes(zstandard.ZstdCompressor().compress(payload))
                    decoded = tempfile.TemporaryFile(dir=folder)
                    with patch("testnet_archive.tempfile.TemporaryFile", return_value=decoded):
                        with self.assertRaises(ValueError):
                            verify_batch(path, 2, 4, limit)
                    self.assertTrue(decoded.closed)
                    self.assertEqual(list(Path(folder).iterdir()), [path])

    def test_compressed_batch(self):
        raw = batch(record(2), record(3), record(4))
        compressed = zstandard.ZstdCompressor().compress(raw)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "batch.xdr.zst"
            path.write_bytes(compressed)
            self.assertEqual(verify_batch(path, 2, 4), 3)
            with self.assertRaisesRegex(ValueError, "decoded data exceeds limit"):
                verify_batch(path, 2, 4, len(raw) - 1)
            for payload in (compressed[:-1], compressed + compressed):
                path.write_bytes(payload)
                with self.assertRaises(ValueError):
                    verify_batch(path, 2, 4)
            path.write_bytes(zstandard.ZstdCompressor().compress(batch(record(2), record(2), record(4))))
            with self.assertRaisesRegex(ValueError, "duplicated"):
                verify_batch(path, 2, 4)
