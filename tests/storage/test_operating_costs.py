"""Offline tests for network-transfer and operating-cost monitoring."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import tempfile
import time
import unittest

from tools.import_jobs import JobStore
from tools.job_metrics import JobMetrics
from tools.storage.operating_costs import (
    assess, load_worker_usage, parse_provider_report,
)


def provider_document():
    return {
        "schema": "stellar-testnet-provider-usage-v1",
        "currency": "USD",
        "observed_at_utc": "2026-12-11T12:00:00Z",
        "period_start_utc": "2026-12-01T00:00:00Z",
        "period_end_utc": "2027-01-01T00:00:00Z",
        "services": [
            {"provider": "Cloudflare", "service": "R2",
             "network_in_bytes": 100, "network_out_bytes": 80, "cost_usd": "7.00"},
            {"provider": "AWS", "service": "EC2",
             "network_in_bytes": 20, "network_out_bytes": 0, "cost_usd": "1.00"},
        ],
    }


def period():
    return (
        datetime(2026, 12, 1, tzinfo=timezone.utc),
        datetime(2027, 1, 1, tzinfo=timezone.utc),
    )


class OperatingCostsTests(unittest.TestCase):
    def test_provider_totals_and_warning_thresholds(self):
        report = parse_provider_report(provider_document())
        start, end = period()
        result = assess(
            start, end, provider_report=report, budget_usd="10.00",
            max_network_egress_bytes=100, warning_percent=80,
        )
        self.assertEqual(result["provider_usage"]["network_in_bytes"], 120)
        self.assertEqual(result["provider_usage"]["network_out_bytes"], 80)
        self.assertEqual(result["provider_usage"]["reported_cost_usd"], "8.00")
        self.assertEqual(result["budget"]["status"], "warning")
        self.assertEqual(result["network_egress"]["status"], "warning")
        self.assertEqual(result["alerts"], [
            {"kind": "reported-operating-cost", "severity": "warning"},
            {"kind": "reported-network-egress", "severity": "warning"},
        ])

    def test_unknown_provider_values_are_not_treated_as_zero(self):
        document = provider_document()
        document["services"][0]["network_out_bytes"] = None
        document["services"][0]["cost_usd"] = None
        report = parse_provider_report(document)
        start, end = period()
        result = assess(
            start, end, provider_report=report, budget_usd="10.00",
            max_network_egress_bytes=100,
        )
        usage = result["provider_usage"]
        self.assertIsNone(usage["network_out_bytes"])
        self.assertEqual(usage["known_network_out_bytes"], 0)
        self.assertFalse(usage["network_out_complete"])
        self.assertIsNone(usage["reported_cost_usd"])
        self.assertEqual(result["budget"]["status"], "unknown")
        self.assertEqual(result["network_egress"]["status"], "unknown")
        self.assertEqual(result["unknown_thresholds"], [
            "reported-network-egress", "reported-operating-cost"
        ])
        self.assertEqual(result["alerts"], [])

    def test_invalid_provider_reports_fail_closed(self):
        invalid = provider_document()
        invalid["services"][0]["cost_usd"] = "NaN"
        with self.assertRaises(ValueError):
            parse_provider_report(invalid)
        invalid = provider_document()
        invalid["services"].append(dict(invalid["services"][0]))
        with self.assertRaises(ValueError):
            parse_provider_report(invalid)
        invalid = provider_document()
        invalid["period_end_utc"] = invalid["period_start_utc"]
        with self.assertRaises(ValueError):
            parse_provider_report(invalid)
        invalid = provider_document()
        invalid["account_id"] = "must-not-be-accepted"
        with self.assertRaises(ValueError):
            parse_provider_report(invalid)

    def test_worker_claim_history_and_separate_cost_estimates(self):
        with tempfile.TemporaryDirectory() as folder:
            database = Path(folder) / "jobs.sqlite"
            store = JobStore(database)
            store.enqueue({"scan_id": 1, "objects": [{"size_bytes": 10}]})
            claimed, _ = store.claim()
            metrics = JobMetrics(claimed, claim_id="test-claim")
            metrics.received_bytes = 1000
            metrics.child_attempts = 1
            metrics.child_reports = 1
            metrics.child_cpu_seconds = 3600
            metrics.cpu_started = time.thread_time() - 1800
            store.record_metrics(claimed, metrics)

            start, end = period()
            worker = load_worker_usage(database, start, end)
            self.assertTrue(worker["available"])
            self.assertEqual(worker["claim_count"], 1)
            self.assertEqual(worker["network_payload_bytes"], 1000)
            self.assertAlmostEqual(worker["worker_cpu_seconds"], 5400, delta=1)
            result = assess(
                start, end, worker_usage=worker,
                worker_transfer_rate="2", worker_compute_rate="3", unit="GB",
            )
            self.assertEqual(result["worker_estimates"]["transfer_usd"], "0.01")
            self.assertIn(result["worker_estimates"]["compute_usd"], {"4.50", "4.51"})
            self.assertIsNone(result["provider_usage"]["reported_cost_usd"])

    def test_missing_claim_history_remains_unknown(self):
        with tempfile.TemporaryDirectory() as folder:
            database = Path(folder) / "jobs.sqlite"
            store = JobStore(database)
            store.enqueue({"scan_id": 1, "objects": [{"size_bytes": 10}]})
            start, end = period()
            worker = load_worker_usage(database, start, end)
            self.assertFalse(worker["available"])
            self.assertIsNone(worker["network_payload_bytes"])
            result = assess(
                start, end, worker_usage=worker, worker_transfer_rate="0.01"
            )
            self.assertEqual(result["unknown_thresholds"], ["worker-transfer-estimate"])

    def test_cli_reads_a_normalized_report(self):
        from tools.storage.operating_costs import main

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "provider-usage.json"
            path.write_text(json.dumps(provider_document()), encoding="utf-8")
            output, errors = io.StringIO(), io.StringIO()
            with redirect_stdout(output), redirect_stderr(errors):
                status = main(["--provider-report", str(path), "--budget-usd", "20.00"])
            result = json.loads(output.getvalue())
            self.assertEqual(status, 0)
            self.assertEqual(result["provider_usage"]["reported_cost_usd"], "8.00")
            self.assertEqual(errors.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
