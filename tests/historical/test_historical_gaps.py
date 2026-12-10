"""Network-free regression tests for historical gap discovery."""

import runpy
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(TOOLS))
gaps = runpy.run_path(str(TOOLS / "testnet/testnet-gaps.py"))

RESET = "2026-08-14"
OLDER = "2026-05-15"


def batch(key, first, last):
    return {"key": key, "first": first, "last": last}


class HistoricalGapsTest(unittest.TestCase):
    def test_leading_internal_and_known_trailing_gaps(self):
        report = gaps["missing_ranges"]([(10, 12), (4, 5), (5, 7), (13, 13)], 15)
        self.assertEqual(report["listed_ranges"], [[4, 7], [10, 13]])
        self.assertEqual(report["missing_ranges"], [[2, 3], [8, 9], [14, 15]])
        self.assertEqual(report["missing_ledger_count"], 6)
        self.assertFalse(report["tail_unknown"])

    def test_unknown_tail_and_empty_listing(self):
        report = gaps["missing_ranges"]([(2, 5)])
        self.assertEqual(report["missing_ranges"], [])
        self.assertEqual(report["assessed_through"], 5)
        self.assertTrue(report["tail_unknown"])
        empty = gaps["missing_ranges"]([])
        self.assertIsNone(empty["assessed_through"])
        self.assertTrue(empty["tail_unknown"])
        self.assertEqual(empty["missing_ranges"], [])
        self.assertEqual(gaps["missing_ranges"]([], 5)["missing_ranges"], [[2, 5]])

    def test_maximum_sequence_and_invalid_bounds(self):
        maximum = 2**32 - 1
        report = gaps["missing_ranges"]([(maximum, maximum)])
        self.assertEqual(report["missing_ranges"], [[2, maximum - 1]])
        for ranges, end in [([(1, 2)], None), ([(4, 3)], None),
                            ([(2, 6)], 5), ([], 1)]:
            with self.subTest(ranges=ranges, end=end), self.assertRaises(ValueError):
                gaps["missing_ranges"](ranges, end)

    def test_full_pagination_keeps_resets_separate(self):
        pages = {
            (None, None): ([{"reset_date": RESET}], "resets-next"),
            (None, "resets-next"): ([{"reset_date": OLDER}], None),
            (RESET, None): ([batch("newer", 8, 10)], "batches-next"),
            (RESET, "batches-next"): ([batch("older", 2, 4)], None),
            (OLDER, None): ([batch("other", 5, 8)], None),
        }
        calls = []

        def loader(reset, token, limit, *, attempts):
            calls.append((reset, token, limit, attempts))
            entries, next_token = pages[reset, token]
            return {"entries": entries, "next_token": next_token}

        report = gaps["discover_gaps"](page_size=2, attempts=1, page_loader=loader)
        self.assertEqual(list(report["resets"]), [OLDER, RESET])
        self.assertEqual(report["resets"][RESET]["missing_ranges"], [[5, 7]])
        self.assertEqual(report["resets"][OLDER]["missing_ranges"], [[2, 4]])
        self.assertEqual(len(calls), 5)
        self.assertTrue(all(call[2:] == (2, 1) for call in calls))

    def test_repeated_tokens_and_duplicate_entries_fail_closed(self):
        for pages in (
            [([], "a"), ([], "b"), ([], "a")],
            [([batch("same", 2, 3)], "a"), ([batch("same", 2, 3)], None)],
        ):
            responses = iter(pages)

            def loader(*args, **kwargs):
                entries, token = next(responses)
                return {"entries": entries, "next_token": token}

            with self.assertRaises(ValueError):
                gaps["discover_gaps"](RESET, page_loader=loader)

    def test_later_page_failure_is_not_a_report(self):
        def loader(reset, token, limit, *, attempts):
            if token is not None:
                raise OSError("listing unavailable")
            return {"entries": [batch("newer", 8, 10)], "next_token": "next"}

        with self.assertRaises(OSError):
            gaps["discover_gaps"](RESET, page_loader=loader)

    def test_known_end_requires_specific_reset(self):
        with self.assertRaises(ValueError):
            gaps["discover_gaps"](expected_last=15)
        report = gaps["discover_gaps"](
            RESET, expected_last=5,
            page_loader=lambda *args, **kwargs: {"entries": [], "next_token": None})
        self.assertEqual(report["resets"][RESET]["missing_ranges"], [[2, 5]])
