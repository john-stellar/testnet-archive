"""Network-free tests for overlapping public batch coverage."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import testnet_archive as archive
from tests.test_inventory import listing, batch, RESET, OLDER


def entry(key, first, last):
    return {"key": key, "first": first, "last": last}


class BatchOverlapTest(unittest.TestCase):
    def test_nested_identical_and_boundary_overlaps(self):
        entries = [entry("outer", 2, 10), entry("nested", 4, 6),
                   entry("identical", 4, 6), entry("boundary", 10, 12),
                   entry("adjacent", 13, 15), entry("disjoint", 17, 17)]
        report = archive.batch_overlaps(reversed(entries))
        self.assertEqual(report["overlapping_batch_keys"],
                         ["boundary", "identical", "nested", "outer"])
        self.assertEqual(report["overlapping_batch_count"], 4)
        self.assertEqual(report["overlap_ranges"], [
            {"first": 4, "last": 6, "batch_count": 3},
            {"first": 10, "last": 10, "batch_count": 2},
        ])
        self.assertEqual(report["duplicate_ledger_count"], 4)
        self.assertEqual(report["redundant_ledger_occurrences"], 7)

    def test_no_overlap_and_maximum_ledger(self):
        empty = {"overlapping_batch_keys": [], "overlapping_batch_count": 0,
                 "overlap_ranges": [], "duplicate_ledger_count": 0,
                 "redundant_ledger_occurrences": 0}
        self.assertEqual(archive.batch_overlaps([]), empty)
        self.assertEqual(archive.batch_overlaps([entry("a", 2, 4), entry("b", 5, 5)]), empty)
        maximum = 2**32 - 1
        report = archive.batch_overlaps([entry("a", 2, maximum), entry("b", 2, maximum)])
        self.assertEqual(report["duplicate_ledger_count"], maximum - 1)
        self.assertEqual(report["redundant_ledger_occurrences"], maximum - 1)
        self.assertEqual(report["overlap_ranges"], [
            {"first": 2, "last": maximum, "batch_count": 2}])

    def test_paginated_inventory_separates_resets_and_preserves_totals(self):
        a, b, c = batch(2, 5), batch(4, 6, "zstd"), batch(7, 8)
        pages = iter([
            listing(resets=[OLDER, RESET]),
            listing(objects=[(OLDER, a, 11)]),
            listing(objects=[(RESET, a, 20)], token="next"),
            listing(objects=[(RESET, b, 30), (RESET, c, 40)]),
        ])
        report = archive.inventory(opener=lambda url: next(pages))["resets"]
        self.assertEqual(report[OLDER]["overlapping_batch_count"], 0)
        row = report[RESET]
        self.assertEqual(row["overlapping_batch_keys"], sorted([a, b]))
        self.assertEqual(row["overlap_ranges"], [{"first": 4, "last": 5, "batch_count": 2}])
        self.assertEqual(row["duplicate_ledger_count"], 2)
        self.assertEqual(row["redundant_ledger_occurrences"], 2)
        self.assertEqual(row["recorded_ledger_count"], 7)
        self.assertEqual(row["batch_count"], 3)
        self.assertEqual(row["size_bytes"], 90)

    def test_adjacent_overlap_segments_with_same_depth(self):
        report = archive.batch_overlaps([
            entry("long", 2, 5), entry("left", 2, 3), entry("right", 4, 5)])
        self.assertEqual(report["overlap_ranges"], [{"first": 2, "last": 5, "batch_count": 2}])
        self.assertEqual(report["overlapping_batch_count"], 3)
