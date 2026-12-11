"""Measure a fixed public read workload against disposable loopback fixtures."""

import csv
import io
import json
import math
import statistics
import unittest
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
from urllib.parse import urlencode

from tests.public import test_reset_coverage as coverage_fixture
from tests.source import test_inventory_api as inventory_fixture
from tests.test_inventory import OLDER, RESET, batch, listing


class PublicQueryLoadTest(unittest.TestCase):
    def test_mixed_public_reads(self):
        inventory = inventory_fixture.InventoryAPITest()
        self.addCleanup(inventory.doCleanups)
        inventory.setUp()
        coverage = coverage_fixture.ResetCoverageAPITest()
        self.addCleanup(coverage.doCleanups)
        coverage.setUp()

        keys = sorted(batch(first, first + 1) for first in range(2, 162, 2))
        inventory.scan(
            listing(resets=[OLDER, RESET]),
            listing(objects=[(OLDER, key, 10) for key in keys]),
            listing(objects=[(RESET, key, 20) for key in keys]),
        )
        query = {"reset": RESET, "status": "listed", "limit": 20}
        first_query = "?" + urlencode(query)
        status, first, _ = inventory.request(first_query)
        self.assertEqual(status, 200)
        self.assertEqual([row["relative_key"] for row in first["objects"]], keys[:20])
        self.assertTrue(all(row["reset_date"] == RESET for row in first["objects"]))
        self.assertTrue(first["next_cursor"])
        next_query = "?" + urlencode({**query, "cursor": first["next_cursor"]})
        status, second, _ = inventory.request(next_query)
        self.assertEqual(status, 200)
        self.assertEqual([row["relative_key"] for row in second["objects"]], keys[20:40])
        self.assertTrue(all(row["reset_date"] == RESET for row in second["objects"]))
        status, exported, _ = inventory.request(first_query + "&format=csv", raw=True)
        self.assertEqual(status, 200)
        rows = list(csv.DictReader(io.StringIO(exported.decode("utf-8"))))
        self.assertEqual([row["relative_key"] for row in rows], keys[:20])

        status, resets, _ = coverage.request("/api/v1/resets")
        self.assertEqual(status, 200)
        self.assertEqual([row["reset_date"] for row in resets["resets"]],
                         [coverage_fixture.EMPTY, OLDER, RESET])
        status, detail, _ = coverage.request("/api/v1/coverage/" + RESET)
        self.assertEqual(status, 200)
        self.assertEqual(detail["reset"]["source_ranges"], [[2, 6], [10, 12]])
        self.assertEqual(detail["reset"]["imported_ranges"], [[3, 5], [11, 11]])
        status, discovery, _ = inventory.request(route="/api/v1")
        self.assertEqual(status, 200)
        self.assertEqual(discovery["version"], "v1")

        cases = [
            ("inventory_page", lambda: inventory.request(first_query), first),
            ("inventory_cursor", lambda: inventory.request(next_query), second),
            ("inventory_csv", lambda: inventory.request(first_query + "&format=csv", raw=True),
             exported),
            ("reset_list", lambda: coverage.request("/api/v1/resets"), resets),
            ("coverage_detail", lambda: coverage.request("/api/v1/coverage/" + RESET), detail),
            ("discovery", lambda: inventory.request(route="/api/v1"), discovery),
        ]
        paths = (inventory.database, coverage.source_db, coverage.resets_db, coverage.imported)
        before = [path.read_bytes() for path in paths]

        def sample(case):
            name, request, expected = case
            start = perf_counter()
            status, body, _ = request()
            self.assertEqual(status, 200, name)
            self.assertEqual(body, expected, name)
            return name, (perf_counter() - start) * 1000

        phases = []
        # Fixed small workload, with no remote target or runtime load controls.
        for workers in (1, 4):
            started = perf_counter()
            with ThreadPoolExecutor(max_workers=workers) as pool:
                samples = list(pool.map(sample, cases * 5))
            elapsed = perf_counter() - started
            self.assertEqual(len(samples), 30)
            metrics = {}
            for name, _, _ in cases:
                values = sorted(value for label, value in samples if label == name)
                self.assertEqual(len(values), 5)
                metrics[name] = {
                    "samples_ms": values,
                    "p50_ms": statistics.median(values),
                    "p95_ms": values[math.ceil(len(values) * 0.95) - 1],
                }
            phases.append({"workers": workers, "requests": len(samples),
                           "elapsed_seconds": elapsed, "endpoints": metrics})

        self.assertEqual([path.read_bytes() for path in paths], before)
        print(json.dumps({"schema": "stellar-testnet-public-query-load-v1",
                          "inventory_objects": 160, "phases": phases}, sort_keys=True))


if __name__ == "__main__":
    unittest.main()
