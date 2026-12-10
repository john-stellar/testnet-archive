"""Verify metadata extracted from public S3 listings without reading payloads."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import testnet_archive as archive
from tests.test_inventory import listing


class ObjectMetadataTest(unittest.TestCase):
    def test_both_suffixes_and_exact_source_keys_across_pages_and_resets(self):
        old = "2025-06-18"
        new = "2025-08-14"
        single = "fffffffd--2.xdr.zstd"
        batch = "FFFFFFFF--0-63/FFFFFFFD--2-63.xdr.zst"
        pages = iter([
            listing(resets=[new, old]),
            listing(objects=[(old, single, 123)], token="next"),
            listing(objects=[(old, batch, 456), (old, "not-a-ledger.json", 1)]),
            listing(objects=[(new, single, 789)]),
        ])
        requests = []

        def opener(url):
            requests.append(url)
            self.assertTrue(url.startswith(archive.BUCKET + "/?"))
            return next(pages)

        report = archive.inventory(opener=opener)
        self.assertEqual(len(requests), 4)
        old_rows = report["resets"][old]["batches"]
        self.assertEqual(old_rows, [
            {"key": single, "source_key": archive.PREFIX + old + "/" + single,
             "first": 2, "last": 2, "size_bytes": 123, "compression": "zstd",
             "compression_suffix": ".zstd"},
            {"key": batch, "source_key": archive.PREFIX + old + "/" + batch,
             "first": 2, "last": 63, "size_bytes": 456, "compression": "zstd",
             "compression_suffix": ".zst"},
        ])
        new_row = report["resets"][new]["batches"][0]
        self.assertEqual(new_row, {
            **old_rows[0], "source_key": archive.PREFIX + new + "/" + single,
            "size_bytes": 789,
        })
        self.assertNotEqual(old_rows[0]["source_key"], new_row["source_key"])
        self.assertEqual(report["resets"][old]["size_bytes"], 579)

    def test_single_page_rejects_invalid_sizes_and_ignores_unsupported_keys(self):
        reset = "2025-06-18"
        key = "FFFFFFFD--2.xdr.zst"
        for size in ("", "0", "-1", "1.5", "1e3"):
            with self.subTest(size=size), self.assertRaisesRegex(ValueError, "object size"):
                archive.list_page(reset, opener=lambda url: listing(objects=[(reset, key, size)]))
        page = archive.list_page(reset, opener=lambda url: listing(objects=[
            (reset, "FFFFFFFD--2.xdr.gz", 10),
            (reset, "FFFFFFFC--2.xdr.zst", 10),
            (reset, key, 42),
        ]))
        self.assertEqual(len(page["entries"]), 1)
        self.assertEqual(page["entries"][0]["compression"], "zstd")
        self.assertEqual(page["entries"][0]["size_bytes"], 42)
