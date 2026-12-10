"""Live regression against immutable, previously observed Testnet exports.

Run explicitly with python -m tests.live.live_historical_regression -v.
The fixture keys, lengths, and compressed SHA-256 pins come from the successful
Historical samples run 47557497420 (PR #3, 2026-12-05), not the current download.
Only public objects are fetched; no backups are committed.
"""

import io
import struct
import sys
import tempfile
import unittest
from pathlib import Path

from stellar_sdk import xdr

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import ledger_header_hash as hashes
import testnet_archive as archive
import verify_ledger_records as records


FIXTURES = (
    ("2025-06-18", "FFF159FF--960000-1023999/FFF0FE33--983500.xdr.zstd",
     983500, 485, 580,
     "55fa93d8f870ae42cc3b6f0a33f9960fb3307ad72bc88d355ace05a32d50ed4f"),
    ("2025-12-17", "FFFFFFFF--0-63999/FFFFC5B1--14926.xdr.zst",
     14926, 448, 580,
     "b36b1f3e55d00860957dedb670448b46c96cd44e8349a35823ebed0d77aacd1f"),
)


class HistoricalLedgerRegression(unittest.TestCase):
    def test_pinned_exports(self):
        with tempfile.TemporaryDirectory() as root:
            for reset, key, seq, compressed_size, decoded_size, digest in FIXTURES:
                with self.subTest(reset=reset, key=key):
                    collected = archive.collect(
                        reset, key, root, compressed_size,
                        max_decoded_bytes=decoded_size, expected_sha256=digest,
                    )
                    artifact = Path(collected["artifact"])
                    self.assertEqual(artifact.stat().st_size, compressed_size)
                    self.assertEqual(collected["artifact_sha256"], digest)
                    self.assertEqual(collected["decoded_size_bytes"], decoded_size)
                    self.assertEqual(records.verify_batch(
                        artifact, seq, seq, decoded_size), 1)
                    self.assertEqual(archive.verify_sequences(
                        artifact, seq, seq, decoded_size), decoded_size)

                    decoded = io.BytesIO()
                    self.assertEqual(archive.validate_payload(
                        artifact, seq, seq, decoded_size, decoded_sink=decoded),
                        decoded_size)
                    raw = decoded.getvalue()
                    # Both pinned exports contain exactly one LedgerCloseMeta.
                    meta = xdr.LedgerCloseMeta.from_xdr_bytes(raw[12:])
                    self.assertEqual(meta.to_xdr_bytes(), raw[12:])
                    entry = getattr(meta, f"v{meta.v}").ledger_header
                    self.assertEqual(hashes.verify_xdr(raw[12:], metadata=True), {
                        "ledger_sequence": seq,
                        "ledger_hash": entry.hash.hash.hex(),
                    })

                    # Derive negative cases from actual XDR, not synthetic ledgers.
                    with self.assertRaises(ValueError):
                        records.verify_records(raw, seq + 1, seq + 1)
                    with self.assertRaises(ValueError):
                        records.verify_records(
                            struct.pack(">III", seq + 1, seq + 1, 1) + raw[12:],
                            seq + 1, seq + 1)
                    with self.assertRaises(ValueError):
                        records.verify_records(raw[:-4], seq, seq)
                    with self.assertRaises(ValueError):
                        records.verify_records(raw + raw[12:], seq, seq)
                    with self.assertRaises(ValueError):
                        records.verify_records(
                            raw[:12] + struct.pack(">i", 99) + raw[16:], seq, seq)
                    entry_raw = entry.to_xdr_bytes()
                    corrupt_hash = bytes([entry_raw[0] ^ 1]) + entry_raw[1:]
                    with self.assertRaisesRegex(ValueError, "header hash mismatch"):
                        hashes.verify_xdr(corrupt_hash)

            audit = archive.audit(root, verify_ledger_sequences=True)
            self.assertEqual(audit["failed"], 0)
            self.assertEqual(len(audit["results"]), len(FIXTURES))
            self.assertEqual(
                {row["reset_date"]: row["artifact_sha256"] for row in audit["results"]},
                {reset: digest for reset, _, _, _, _, digest in FIXTURES},
            )
            chain = archive.audit(root, verify_hash_chain=True)
            self.assertEqual(chain["failed"], 0)
            self.assertEqual(
                {row["status"] for row in chain["results"]}, {"header-chain-match"})
            # A reset boundary must never be treated as an adjacent ledger link.
            self.assertEqual(chain["hash_continuity"],
                             {reset: [] for reset, _, _, _, _, _ in FIXTURES})


if __name__ == "__main__":
    unittest.main()
