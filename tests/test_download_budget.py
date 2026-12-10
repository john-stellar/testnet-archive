"""Deterministic offline tests for download resource budgets."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from download_budget import DownloadBudget, WINDOW_SECONDS


class DownloadBudgetTest(unittest.TestCase):
    def test_bounded_admission_and_refill(self):
        now = [0]
        budget = DownloadBudget(requests=2, bytes_per_window=100,
                                clock=lambda: now[0])
        self.assertTrue(budget.allow_request())
        self.assertTrue(budget.allow_request())
        self.assertFalse(budget.allow_request())
        self.assertTrue(budget.reserve_bytes(100))
        self.assertFalse(budget.reserve_bytes(1))
        now[0] += WINDOW_SECONDS / 2
        self.assertTrue(budget.allow_request())
        self.assertFalse(budget.allow_request())
        self.assertTrue(budget.reserve_bytes(50))
        self.assertFalse(budget.reserve_bytes(1))
        now[0] += WINDOW_SECONDS * 10
        self.assertTrue(budget.reserve_bytes(100))
        self.assertFalse(budget.reserve_bytes(1))

    def test_concurrency_and_invalid_reservations(self):
        budget = DownloadBudget(active=1)
        self.assertTrue(budget.acquire())
        self.assertFalse(budget.acquire())
        budget.release()
        self.assertTrue(budget.acquire())
        budget.release()
        for size in (0, -1, True, 1.5):
            with self.assertRaises(ValueError):
                budget.reserve_bytes(size)


if __name__ == "__main__":
    unittest.main()
