"""Check independent XDR header digests and metadata union dispatch."""

import hashlib
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import ledger_header_hash as verifier

# Hand-encoded Stellar LedgerHeader, not an observed network ledger.
HEADER = (struct.pack(">I", 23) + b"\x11" * 32 + b"\x22" * 32
          + struct.pack(">QII", 1700000000, 0, 0) + b"\x33" * 32 + b"\x44" * 32
          + struct.pack(">IqqIQIII", 42, 1000000000, 123, 0, 1, 100, 5000000, 1000)
          + b"\x55" * 128 + struct.pack(">I", 0))
DIGEST = bytes.fromhex("f6f1609f9d82635d46480e732a66e2dc5ee0784f004b84179621f77d5c626629")
ENTRY = DIGEST + HEADER + bytes(4)


def meta_record(version, entry):
    # Empty tx set and processing vectors; v1/v2 carry the generalized tx set.
    if version == 0:
        return struct.pack(">I", 0) + entry + bytes(48)
    return (struct.pack(">II", version, 0) + entry + struct.pack(">I", 1)
            + bytes(64 if version == 1 else 60))


class LedgerHeaderHashTest(unittest.TestCase):
    def test_header_entry(self):
        self.assertEqual(hashlib.sha256(HEADER).digest(), DIGEST)
        self.assertEqual(verifier.verify_xdr(ENTRY),
                         {"ledger_sequence": 42, "ledger_hash": DIGEST.hex()})

    def test_metadata_versions(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                self.assertEqual(verifier.verify_xdr(meta_record(version, ENTRY), metadata=True),
                                 {"ledger_sequence": 42, "ledger_hash": DIGEST.hex()})

    def test_corruption(self):
        bad_hash = bytes([ENTRY[0] ^ 1]) + ENTRY[1:]
        bad_header = ENTRY[:36] + bytes([ENTRY[36] ^ 1]) + ENTRY[37:]
        for entry in (bad_hash, bad_header):
            with self.assertRaisesRegex(ValueError, "ledger 42: header hash mismatch"):
                verifier.verify_xdr(entry)
            for version in (0, 1, 2):
                with self.assertRaisesRegex(ValueError, "header hash mismatch"):
                    verifier.verify_xdr(meta_record(version, entry), metadata=True)

    def test_invalid_xdr(self):
        for data in (ENTRY[:-1], ENTRY + bytes(4), b"", ENTRY[:-4] + struct.pack(">I", 9)):
            with self.assertRaises(ValueError):
                verifier.verify_xdr(data)
        with self.assertRaises(ValueError):
            verifier.verify_xdr(struct.pack(">I", 9), metadata=True)
