"""Network-free sampling tests using the real collector and synthetic XDR."""

import io
import struct
import sys
import tempfile
import unittest
from pathlib import Path

import zstandard

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import testnet_archive as archive
import testnet_samples as samples

DATES = ["2025-01-01", "2025-04-01", "2025-07-01", "2025-10-01"]
KEY = "FFFFFFFD--2.xdr.zst"
PAYLOAD = zstandard.ZstdCompressor().compress(struct.pack(">IIII", 2, 2, 1, 0))


def listing(reset, token, limit):
    if reset is None:
        dates = DATES[:2] if token is None else DATES[2:]
        return {"entries": [{"reset_date": date} for date in dates],
                "next_token": "second" if token is None else None}
    if token is None:
        return {"entries": [{"key": KEY, "first": 2, "last": 2,
                             "size_bytes": samples.MAX_BYTES + 1}], "next_token": "next"}
    return {"entries": [{"key": KEY, "first": 2, "last": 2,
                         "size_bytes": len(PAYLOAD)}], "next_token": None}


class Response(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}


class SampleTest(unittest.TestCase):
    def test_historical_selection_and_actual_collection(self):
        def collector(reset, key, root, max_bytes, **kwargs):
            return archive.collect(reset, key, root, max_bytes,
                                   opener=lambda url: Response(PAYLOAD), **kwargs)

        with tempfile.TemporaryDirectory() as root:
            report = samples.sample(root, listing, collector)
            self.assertEqual([r["reset_date"] for r in report["samples"]], [DATES[0], DATES[-2]])
            self.assertEqual(len(list(Path(root).rglob("*.backup"))), 2)
            for row in report["samples"]:
                self.assertEqual(row["ledger_range"], {"first": 2, "last": 2})
                self.assertEqual(row["size_bytes"], len(PAYLOAD))
                self.assertEqual(len(row["artifact_sha256"]), 64)

    def test_repeated_token_rejected(self):
        def repeated(reset, token, limit):
            return {"entries": [], "next_token": "repeat"}
        with self.assertRaisesRegex(ValueError, "repeated"):
            samples.historical_resets(repeated)

    def test_insufficient_historical_resets_rejected(self):
        def short(reset, token, limit):
            return {"entries": [{"reset_date": DATES[0]}], "next_token": None}
        with self.assertRaisesRegex(ValueError, "at least two"):
            samples.historical_resets(short)

    def test_no_eligible_object_rejected(self):
        def empty(reset, token, limit):
            return {"entries": [], "next_token": None}
        with self.assertRaisesRegex(ValueError, "no eligible"):
            samples.select_sample(DATES[0], empty)

    def test_corrupt_download_rejected(self):
        def collector(reset, key, root, max_bytes, **kwargs):
            return archive.collect(reset, key, root, max_bytes,
                                   opener=lambda url: Response(b"bad"), **kwargs)
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(ValueError):
                samples.sample(root, listing, collector)
