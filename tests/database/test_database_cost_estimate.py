"""Offline database cost scenario tests using the sampled estimator's contract."""

from tools import tool_path
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[2] / "tools"


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, tool_path(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


costs = load("database_costs", "estimate-database-costs.py")
storage = load("storage_estimate_for_costs", "estimate-storage.py")


def report(unit=10**9, empty=False):
    """Exercise the actual upstream estimator without downloading any data."""
    def listing(reset, token, limit, *, attempts):
        rows = [{"reset_date": "2025-06-18"}] if reset is None else (
            [] if empty else [
                {"key": "a", "first": 2, "last": 4, "size_bytes": unit},
                {"key": "b", "first": 4, "last": 6, "size_bytes": unit},
            ])
        return {"entries": rows, "next_token": None}

    def sample(reset, batch, *, attempts):
        return {"compressed_bytes": unit, "decoded_bytes": 3 * unit,
                "database_bytes": 2 * unit, "ledger_count": 3,
                "transaction_count": 0, "event_count": 0}

    return storage.estimate(listing, sample_reader=sample, samples_per_reset=1,
                            reset="2025-06-18", first=3, last=5)


class DatabaseCostsTest(unittest.TestCase):
    def scenario(self, data=None, **options):
        return costs.estimate_costs(report() if data is None else data, **{
            "storage_rate": "0.25", "processing_rate": "0.60", "throughput": "2",
            **options,
        })

    def test_sample_projection_storage_copies_and_processing(self):
        result = self.scenario(copies=2, storage_multiplier="1.25")
        self.assertEqual(result["sampled_selection"]["object_count"], 2)
        self.assertEqual(result["sampled_selection"]["estimated_decoded_bytes"], 6 * 10**9)
        self.assertEqual(result["sampled_selection"]["estimated_database_bytes"], 4 * 10**9)
        self.assertEqual(result["estimated_billable_database_bytes"], 10 * 10**9)
        self.assertEqual(result["estimated_monthly_storage_usd"], "2.50")
        self.assertEqual(result["estimated_annual_storage_usd"], "30.00")
        self.assertEqual(result["estimated_processing_hours"], "3.000")
        self.assertEqual(result["estimated_one_time_processing_usd"], "1.80")

    def test_binary_unit_and_round_independently(self):
        result = self.scenario(report(2**30), unit="GiB", storage_rate="0.001",
                               processing_rate="0.001", throughput="7")
        self.assertEqual(result["estimated_monthly_storage_usd"], "0.01")
        self.assertEqual(result["estimated_annual_storage_usd"], "0.05")
        self.assertEqual(result["estimated_processing_hours"], "0.858")
        self.assertEqual(result["estimated_one_time_processing_usd"], "0.01")
        self.assertEqual(result["assumptions"]["bytes_per_unit"], 2**30)

    def test_empty_selection_and_zero_rates(self):
        result = self.scenario(report(empty=True))
        for field in ("estimated_monthly_storage_usd", "estimated_annual_storage_usd",
                      "estimated_one_time_processing_usd"):
            self.assertEqual(result[field], "0.00")
        self.assertEqual(result["estimated_processing_hours"], "0.000")
        result = self.scenario(storage_rate="0", processing_rate="0")
        self.assertEqual(result["estimated_one_time_processing_usd"], "0.00")
        self.assertEqual(result["estimated_monthly_storage_usd"], "0.00")

    def test_invalid_assumptions(self):
        for options in (
            {"storage_rate": "-1"}, {"storage_rate": "NaN"},
            {"processing_rate": "Infinity"}, {"processing_rate": "1e4"},
            {"throughput": "0"}, {"throughput": 3}, {"unit": "MB"},
            {"copies": True}, {"copies": 0}, {"storage_multiplier": "0.9"},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.scenario(**options)

    def test_incomplete_or_inconsistent_report(self):
        data = report()
        for mutate in (
            lambda d: d.pop("estimated_total_database_bytes"),
            lambda d: d.update(estimated_total_decoded_bytes=True),
            lambda d: d.update(total_objects=5),
            lambda d: d["resets"][0].update(samples=[]),
            lambda d: d["resets"][0].update(estimated_database_bytes=1),
            lambda d: d["resets"][0]["samples"][0].update(stratum_objects=1),
            lambda d: d["resets"][0]["samples"][0].update(estimated_decoded_bytes=0),
            lambda d: d["resets"].append(copy.deepcopy(d["resets"][0])),
        ):
            broken = copy.deepcopy(data)
            mutate(broken)
            with self.assertRaises(ValueError):
                self.scenario(broken)

    def test_cli_json_and_fail_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.json"
            command = [sys.executable, str(TOOLS / "estimate/estimate-database-costs.py"), str(path),
                       "--storage-usd-per-unit-month", "0.25",
                       "--processing-usd-per-hour", "0.60", "--decoded-units-per-hour", "2"]
            path.write_text(json.dumps(report()), encoding="utf-8")
            output = subprocess.run(command, capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(output.stdout)["estimated_monthly_storage_usd"], "1.00")
            for invalid in ('{"resets":[],"resets":[]}', '{"value":NaN}', '{"resets":[]}'):
                path.write_text(invalid, encoding="utf-8")
                output = subprocess.run(command, capture_output=True, text=True)
                self.assertNotEqual(output.returncode, 0)
                self.assertEqual(output.stdout, "")
