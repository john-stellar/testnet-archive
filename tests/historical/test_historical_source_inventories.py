"""Offline replay of representative, previously observed Galexie source inventories.

The four reset dates are from research/galexie-reset-inventory.md (2026-12-05).
The two object keys and byte sizes are from the historical samples run
47557497420, also pinned in tests/live/live_historical_regression.py.
These are selected historical objects, not complete inventories of either reset.
Pagination and the empty intermediate page are constructed for regression
coverage; they are not claimed to reproduce the original S3 responses.
"""
import runpy
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from tests.test_inventory import archive, listing

TOOLS = Path(__file__).resolve().parents[2] / "tools"
estimate = runpy.run_path(str(TOOLS / "estimate/estimate-storage.py"))["estimate"]
discover_gaps = runpy.run_path(str(TOOLS / "testnet/testnet-gaps.py"))["discover_gaps"]

DATES = ("2025-06-18", "2025-08-14", "2025-12-17", "2025-12-18")
OLD, NEW = DATES[0], DATES[2]
OBJECTS = (
    (OLD, "FFF159FF--960000-1023999/FFF0FE33--983500.xdr.zstd", 485),
    (NEW, "FFFFFFFF--0-63999/FFFFC5B1--14926.xdr.zst", 448),
)
SEQUENCES = {OLD: 983500, NEW: 14926}


class HistoricalSourceInventoriesTest(unittest.TestCase):
    def replay(self, pages):
        """Serve each page once, checking the actual public listing request."""
        remaining = dict(pages)

        def opener(url):
            parts = urlsplit(url)
            self.assertEqual((parts.scheme, parts.netloc, parts.path),
                             ("https", "aws-public-blockchain.s3.amazonaws.com", "/"))
            query = parse_qs(parts.query)
            self.assertEqual(query["list-type"], ["2"])
            prefix = query["prefix"][0]
            self.assertTrue(prefix.startswith(archive.PREFIX))
            reset = prefix[len(archive.PREFIX):].rstrip("/") or None
            self.assertEqual(query["prefix"], [archive.PREFIX + (reset + "/" if reset else "")])
            self.assertEqual(query.get("delimiter"), ["/"] if reset is None else None)
            token = query.get("continuation-token", [None])[0]
            return remaining.pop((reset, token))

        self.addCleanup(lambda: self.assertFalse(remaining, "unconsumed listing pages"))
        return opener

    def sample_replay(self):
        # The root listing is restricted to the two sampled resets, so the
        # other observed resets are never misrepresented as empty inventories.
        return self.replay({
            (None, None): listing(resets=[OLD], token="root+/="),
            (None, "root+/="): listing(resets=[NEW]),
            (OLD, None): listing(token="object+/="),
            (OLD, "object+/="): listing(objects=[OBJECTS[0]]),
            (NEW, None): listing(objects=[OBJECTS[1]]),
        })

    def test_observed_reset_prefixes_across_pages(self):
        opener = self.replay({
            (None, None): listing(resets=DATES[:2], token="reset+/="),
            (None, "reset+/="): listing(resets=DATES[2:]),
        })
        report = archive.list_resets(limit=2, opener=opener, attempts=1)
        self.assertEqual(report["entries"], [{"reset_date": date} for date in DATES])
        self.assertIsNone(report["next_token"])

    def test_partitioned_historical_objects_and_reset_specific_coverage(self):
        report = archive.inventory(limit=1, opener=self.sample_replay(), attempts=1)
        self.assertEqual(list(report["resets"]), [OLD, NEW])
        for reset, key, size in OBJECTS:
            with self.subTest(reset=reset):
                seq = SEQUENCES[reset]
                row = report["resets"][reset]
                self.assertEqual(row["batches"], [{
                    "key": key, "source_key": archive.PREFIX + reset + "/" + key,
                    "first": seq, "last": seq, "size_bytes": size,
                    "compression": "zstd", "compression_suffix": Path(key).suffix,
                }])
                self.assertEqual(row["batch_count"], 1)
                self.assertEqual(row["size_bytes"], size)
                self.assertEqual(row["ranges"], [[seq, seq]])
                self.assertEqual(row["leading_gap"], [2, seq - 1])
                self.assertEqual(row["internal_gaps"], [])
                self.assertEqual(row["recorded_ledger_count"], 1)
                self.assertEqual(row["duplicate_ledger_count"], 0)
                self.assertEqual(row["last_available_ledger"], seq)
                self.assertAlmostEqual(row["coverage_fraction_through_last_available"], 1 / (seq - 1))

    def test_gap_and_storage_consumers_replay_same_historical_objects(self):
        gap_opener = self.sample_replay()
        def gap_reader(reset, token, limit, *, attempts):
            return archive.list_page(reset, token, limit, opener=gap_opener, attempts=attempts)

        report = discover_gaps(page_size=1, attempts=1, page_loader=gap_reader)
        self.assertEqual(list(report["resets"]), [OLD, NEW])
        for reset, seq in SEQUENCES.items():
            row = report["resets"][reset]
            self.assertEqual(row["listed_ranges"], [[seq, seq]])
            self.assertEqual(row["missing_ranges"], [[2, seq - 1]])
            self.assertEqual(row["missing_ledger_count"], seq - 2)
            self.assertEqual(row["assessed_through"], seq)
            self.assertIsNone(row["expected_last"])
            self.assertTrue(row["tail_unknown"])

        storage_opener = self.sample_replay()
        def storage_reader(reset, token, limit, *, attempts):
            return archive.list_page(reset, token, limit, opener=storage_opener, attempts=attempts)

        sizes = estimate(storage_reader, attempts=1)
        self.assertEqual(sizes["resets"], [
            {"reset_date": OLD, "object_count": 1, "compressed_bytes": 485},
            {"reset_date": NEW, "object_count": 1, "compressed_bytes": 448},
        ])
        self.assertEqual(sizes["total_objects"], 2)
        self.assertEqual(sizes["total_compressed_bytes"], 933)


if __name__ == "__main__":
    unittest.main()
