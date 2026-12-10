"""Network-free regression tests for compressed storage estimates."""

import runpy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
estimate = runpy.run_path(str(Path(__file__).resolve().parents[2] / "tools" / "estimate/estimate-storage.py"))["estimate"]


def page(entries, token=None):
    return {"entries": entries, "next_token": token}


def batch(key, size):
    return {"key": key, "size_bytes": size}


class StorageEstimateTest(unittest.TestCase):
    def test_all_pages_and_resets(self):
        first, second, empty = "2026-01-01", "2026-04-01", "2026-07-01"
        pages = {
            (None, None): page([{"reset_date": second}], "r"),
            (None, "r"): page([{"reset_date": first}, {"reset_date": empty}]),
            (first, None): page([batch("same.xdr.zst", 2**40)], "b"),
            (first, "b"): page([batch("same.xdr.zstd", 13)]),
            (second, None): page([batch("same.xdr.zst", 29)]),
            (empty, None): page([]),
        }
        calls = []

        def reader(reset, token, limit, *, attempts):
            self.assertEqual((limit, attempts), (1000, 2))
            calls.append((reset, token))
            return pages[(reset, token)]

        report = estimate(reader, attempts=2)
        self.assertEqual(report["resets"], [
            {"reset_date": first, "object_count": 2, "compressed_bytes": 2**40 + 13},
            {"reset_date": second, "object_count": 1, "compressed_bytes": 29},
            {"reset_date": empty, "object_count": 0, "compressed_bytes": 0},
        ])
        self.assertEqual(report["total_compressed_bytes"], 2**40 + 42)
        self.assertEqual(report["total_objects"], 3)
        self.assertCountEqual(calls, pages.keys())

    def test_duplicate_batch_across_pages_fails(self):
        def reader(reset, token, limit, *, attempts):
            if reset is None:
                return page([{"reset_date": "2026-01-01"}])
            return page([batch("duplicate", 4)], "next" if token is None else None)
        with self.assertRaisesRegex(ValueError, "duplicate listed key"):
            estimate(reader)

    def test_token_cycle_fails(self):
        def reader(reset, token, limit, *, attempts):
            return page([], {None: "a", "a": "b", "b": "a"}[token])
        with self.assertRaisesRegex(ValueError, "continuation token"):
            estimate(reader)

    def test_failed_page_is_not_a_partial_total(self):
        def reader(reset, token, limit, *, attempts):
            if token:
                raise OSError("listing unavailable")
            if reset is None:
                return page([{"reset_date": "2026-01-01"}])
            return page([batch("first", 3)], "next")
        with self.assertRaisesRegex(OSError, "listing unavailable"):
            estimate(reader)

    def test_invalid_size_fails(self):
        for size in (0, -1, True, "4"):
            with self.subTest(size=size):
                def reader(reset, token, limit, *, attempts):
                    return page([batch("invalid", size)] if reset else [{"reset_date": "2026-01-01"}])
                with self.assertRaisesRegex(ValueError, "object size"):
                    estimate(reader)

    def test_selected_reset_only_lists_its_batches(self):
        reset = "2026-01-01"
        calls = []
        def reader(date, token, limit, *, attempts):
            calls.append((date, token))
            if date is None:
                return page([{"reset_date": "2026-04-01"}], "r") if token is None else page([{"reset_date": reset}])
            self.assertEqual(date, reset)
            return page([batch("a", 123)])
        report = estimate(reader, reset=reset)
        self.assertEqual(report["resets"], [{"reset_date": reset, "object_count": 1, "compressed_bytes": 123}])
        self.assertEqual(calls, [(None, None), (None, "r"), (reset, None)])

    def test_selected_range_counts_full_objects_and_reports_gaps(self):
        reset = "2026-01-01"
        def obj(key, size, first, last):
            return dict(batch(key, size), first=first, last=last)
        def reader(date, token, limit, *, attempts):
            if date is None:
                return page([{"reset_date": reset}])
            if token is None:
                return page([obj("before", 99, 2, 9), obj("a.zst", 100, 10, 14),
                             obj("b.zstd", 200, 12, 18)], "next")
            return page([obj("c.zst", 300, 21, 25), obj("after", 99, 26, 30)])
        report = estimate(reader, reset=reset, first=11, last=23)
        self.assertEqual(report["total_objects"], 3)
        self.assertEqual(report["total_compressed_bytes"], 600)
        self.assertEqual(report["resets"][0]["requested_range"], {"first": 11, "last": 23})
        self.assertEqual(report["resets"][0]["missing_ranges"], [[19, 20]])
        self.assertEqual(report["resets"][0]["listed_ledger_count"], 11)
        empty = estimate(reader, reset=reset, first=31, last=2**32-1)["resets"][0]
        self.assertEqual(empty["compressed_bytes"], 0)
        self.assertEqual(empty["missing_ranges"], [[31, 2**32-1]])
        self.assertEqual(empty["listed_ledger_count"], 0)
        boundary = estimate(reader, reset=reset, first=18, last=21)
        self.assertEqual(boundary["total_compressed_bytes"], 500)

    def test_invalid_selection_and_unknown_reset(self):
        reset = "2026-01-01"
        def reader(date, token, limit, *, attempts):
            self.assertIsNone(date)
            return page([{"reset_date": reset}])
        for kwargs in ({"first": 2, "last": 5}, {"reset": reset, "first": 2},
                       {"reset": reset, "first": 5, "last": 4},
                       {"reset": reset, "first": True, "last": 10},
                       {"reset": reset, "first": 1, "last": 2},
                       {"reset": reset, "first": 2, "last": 2**32},
                       {"reset": "20260101"}, {"reset": "2026-02-30"},
                       {"reset": "2026-04-01"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                estimate(reader, **kwargs)

    def test_range_scan_rejects_invalid_bounds_and_incomplete_pages(self):
        reset = "2026-01-01"
        for bad in ({"first": 1, "last": 5}, {"first": 9, "last": 2}, {"first": True, "last": 4}, {}):
            def reader(date, token, limit, *, attempts):
                return page([{"reset_date": reset}]) if date is None else page([dict(batch("bad", 7), **bad)])
            with self.assertRaisesRegex(ValueError, "ledger bounds"):
                estimate(reader, reset=reset, first=2, last=5)
        def failed(date, token, limit, *, attempts):
            if date is None:
                return page([{"reset_date": reset}])
            if token:
                raise OSError("later page unavailable")
            return page([dict(batch("first", 7), first=2, last=5)], "next")
        with self.assertRaises(OSError):
            estimate(failed, reset=reset, first=2, last=5)

    def test_incremental_storage_preserves_gross_and_coverage(self):
        reset, other = "2026-01-01", "2026-04-01"
        rows = [
            {"key": "a", "first": 2, "last": 10, "size_bytes": 100},
            {"key": "b", "first": 8, "last": 15, "size_bytes": 200},
            {"key": "c", "first": 20, "last": 25, "size_bytes": 300},
        ]
        def reader(date, token, limit, *, attempts):
            return page(rows if date else [{"reset_date": reset}, {"reset_date": other}])
        def identity(date, key, first, last, size):
            return (date, "v1.1/stellar/ledgers/testnet/" + date + "/" + key,
                    first, last, size)
        retained = {identity(reset, "a", 2, 10, 100), identity(reset, "b", 8, 15, 199),
                    identity(other, "c", 20, 25, 300)}
        report = estimate(reader, retained=retained)
        self.assertEqual(report["total_compressed_bytes"], 1200)
        self.assertEqual(report["retained_compressed_bytes"], 400)
        self.assertEqual(report["incremental_compressed_bytes"], 800)
        self.assertEqual(report["incremental_object_count"], 4)
        clipped = estimate(reader, reset=reset, first=5, last=22, retained=retained)
        self.assertEqual(clipped["resets"][0]["missing_ranges"], [[16, 19]])
        self.assertEqual(clipped["incremental_compressed_bytes"], 500)
        self.assertEqual(estimate(reader, retained={})["incremental_compressed_bytes"], 1200)
        self.assertNotIn("incremental_compressed_bytes", estimate(reader))
