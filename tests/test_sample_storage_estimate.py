"""Network-free tests for representative decoded and database storage estimates."""
import runpy
import sys
import tempfile
import unittest
from pathlib import Path

import zstandard

from test_verify_ledger_records import batch as xdr_batch, record

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
estimator = runpy.run_path(str(TOOLS / "estimate-storage.py"))


class SampleStorageTest(unittest.TestCase):
    def test_strata_and_per_reset_extrapolation(self):
        def obj(seq, size):
            return {"key": str(seq), "first": seq, "last": seq, "size_bytes": size}

        inventory = {
            "2026-01-01": [obj(5, 10), obj(2, 1), obj(4, 20), obj(3, 3)],
            "2026-04-01": [obj(2, 7)],
            "2026-07-01": [],
        }
        def reader(reset, token, limit, *, attempts):
            rows = ([{"reset_date": date} for date in inventory] if reset is None
                    else inventory[reset])
            return {"entries": rows, "next_token": None}

        def sampler(reset, row, *, attempts):
            size = row["size_bytes"]
            multiplier = 2 if reset == "2026-01-01" else 5
            return {"compressed_bytes": size, "decoded_bytes": size * multiplier,
                    "database_bytes": size * multiplier + 1}

        report = estimator["estimate"](reader, sample_reader=sampler, samples_per_reset=2)
        first, second, empty = report["resets"]
        self.assertEqual([row["key"] for row in first["samples"]], ["3", "4"])
        self.assertEqual(first["estimated_decoded_bytes"], 68)
        self.assertEqual(first["estimated_database_bytes"], 72)
        self.assertEqual(second["estimated_decoded_bytes"], 35)
        self.assertEqual(empty["samples"], [])
        self.assertEqual(report["estimated_total_decoded_bytes"], 103)
        self.assertEqual(report["estimated_total_database_bytes"], 108)

    def test_sample_failure_or_size_change_is_not_a_partial_estimate(self):
        row = {"key": "batch", "first": 2, "last": 3, "size_bytes": 10}
        def mismatch(reset, batch, *, attempts):
            return {"compressed_bytes": 9, "decoded_bytes": 100, "database_bytes": 100}
        with self.assertRaisesRegex(ValueError, "differs from listing"):
            estimator["sample_estimate"]("2026-01-01", [row], mismatch, 3, 2)
        with self.assertRaisesRegex(ValueError, "compressed limit"):
            estimator["measure_sample"]("2026-01-01", row, attempts=1,
                                        max_compressed_bytes=9, max_decoded_bytes=100)

    def test_real_xdr_and_sqlite_measurement(self):
        raw = xdr_batch(record(2), record(3), record(4))
        with tempfile.TemporaryDirectory() as folder:
            artifact = Path(folder) / "sample.zst"
            database = Path(folder) / "sample.sqlite"
            artifact.write_bytes(zstandard.ZstdCompressor().compress(raw))
            result = estimator["measure_database"](artifact, "2026-01-01", 2, 4,
                                                    len(raw), database)
            self.assertEqual(result["decoded_bytes"], len(raw))
            self.assertEqual(result["ledger_count"], 3)
            self.assertEqual(result["transaction_count"], 0)
            self.assertEqual(result["database_bytes"], database.stat().st_size)
            self.assertGreater(result["database_bytes"], 0)
            with self.assertRaisesRegex(ValueError, "decoded data exceeds limit"):
                estimator["measure_database"](artifact, "2026-01-01", 2, 4,
                                              len(raw) - 1, Path(folder) / "limited.sqlite")

    def test_selected_range_samples_only_intersecting_objects(self):
        rows = [{"key": str(seq), "first": seq, "last": seq + 1, "size_bytes": 10}
                for seq in (2, 4, 6, 8)]
        def reader(reset, token, limit, *, attempts):
            return {"entries": rows if reset else [{"reset_date": "2026-01-01"}],
                    "next_token": None}
        selected = []
        def sampler(reset, batch, *, attempts):
            selected.append(batch["key"])
            return {"compressed_bytes": 10, "decoded_bytes": 20, "database_bytes": 30}
        report = estimator["estimate"](reader, reset="2026-01-01", first=5, last=6,
                                       sample_reader=sampler)
        self.assertEqual(selected, ["4", "6"])
        self.assertEqual(report["estimated_total_decoded_bytes"], 40)
        self.assertEqual(report["estimated_total_database_bytes"], 60)
        self.assertEqual(report["resets"][0]["listed_ledger_count"], 2)
