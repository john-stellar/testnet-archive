"""Network-free regression tests for compressed storage estimates."""

import runpy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
estimate = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tools" / "estimate-storage.py"))["estimate"]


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
