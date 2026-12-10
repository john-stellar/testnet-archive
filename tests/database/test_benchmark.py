"""Verify benchmark calculations and real PostgreSQL result/cleanup behavior."""

import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from database_benchmark import benchmark, nearest_rank, validate_size, workloads


class BenchmarkTest(unittest.TestCase):
    def test_percentiles_and_bounds(self):
        self.assertEqual(nearest_rank([4, 1, 2, 3], .95), 4)
        self.assertEqual(nearest_rank([4, 1, 2, 3], .5), 2)
        for args in ((127, 3), (1000001, 3), (128, 2), (128, 1001)):
            with self.assertRaises(ValueError):
                validate_size(*args)

    def test_workload_expected_results(self):
        cases = list(workloads(10000))
        self.assertEqual(len(cases), 7)
        self.assertEqual(len({item[0] for item in cases}), 7)
        self.assertEqual([len(item[3]) for item in cases], [1, 50, 2, 50, 50, 50, 50])


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_MIGRATION_DSN"), "PostgreSQL not configured")
class PostgreSQLBenchmarkTest(unittest.TestCase):
    def test_report_and_cleanup(self):
        import psycopg
        with psycopg.connect(os.environ["ARCHIVE_TEST_MIGRATION_DSN"], autocommit=True) as db:
            def schemas():
                return db.execute("SELECT nspname FROM pg_namespace "
                                  "WHERE left(nspname, 10) = 'benchmark_' "
                                  "ORDER BY nspname").fetchall()

            before = schemas()
            path = db.execute("SHOW search_path").fetchone()
            timeout = db.execute("SHOW statement_timeout").fetchone()
            report = benchmark(db, rows=256, repeats=3)
            self.assertEqual(report["ledgers_per_reset"], 256)
            self.assertEqual(report["reset_count"], 2)
            self.assertEqual(len(report["workloads"]), 7)
            for row in report["workloads"]:
                self.assertGreater(row["rows_returned"], 0)
                self.assertEqual(len(row["samples_ms"]), 3)
                self.assertGreaterEqual(row["p95_ms"], row["p50_ms"])
                self.assertIn("Plan", row["explain"])
                self.assertIn("Execution Time", row["explain"])
            self.assertEqual(schemas(), before)
            self.assertEqual(db.execute("SHOW search_path").fetchone(), path)
            self.assertEqual(db.execute("SHOW statement_timeout").fetchone(), timeout)
            with patch("database_benchmark.measure", side_effect=ValueError("injected")):
                with self.assertRaisesRegex(ValueError, "injected"):
                    benchmark(db, rows=128, repeats=3)
            self.assertEqual(schemas(), before)
            self.assertEqual(db.execute("SHOW search_path").fetchone(), path)
            self.assertEqual(db.execute("SHOW statement_timeout").fetchone(), timeout)
