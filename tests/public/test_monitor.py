import argparse
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "public_monitor", Path(__file__).resolve().parents[2] / "tools/public/monitor.py"
)
monitor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(monitor)


class PublicMonitorTests(unittest.TestCase):
    def runner(self, status="200", mime="text/html", elapsed="0.2",
               body="<title>Stellar Testnet Archive</title>", code=0):
        def run(command, **kwargs):
            self.assertIn("--max-time", command)
            self.assertIn("--max-filesize", command)
            self.assertNotIn("--location", command)
            self.assertEqual(kwargs["timeout"], 12)
            Path(command[command.index("--output") + 1]).write_text(body, encoding="utf-8")
            return subprocess.CompletedProcess(
                command, code, f"{status}\n{mime}\n{elapsed}", ""
            )
        return run

    def test_success_and_slow_response(self):
        target = monitor.targets()[0]
        result = monitor.probe(target, 3, self.runner())
        self.assertTrue(result["available"])
        self.assertEqual(result["status_code"], 200)
        self.assertEqual(result["response_seconds"], 0.2)
        self.assertFalse(result["slow"])
        result = monitor.probe(target, 3, self.runner(elapsed="3.1"))
        self.assertTrue(result["available"])
        self.assertTrue(result["slow"])

    def test_bad_status_content_or_transport(self):
        target = monitor.targets()[0]
        for options in ({"status": "302"}, {"status": "503"},
                        {"mime": "text/plain"}, {"body": "wrong page"},
                        {"elapsed": "nan"}, {"code": 28}):
            with self.subTest(options=options):
                result = monitor.probe(target, 3, self.runner(**options))
                self.assertFalse(result["available"])
                self.assertIsNotNone(result["error"])
                if "status" in options:
                    self.assertEqual(result["status_code"], int(options["status"]))

    def test_json_contract(self):
        target = monitor.targets()[1]
        for document, valid in (({"schema": "stellar-testnet-archive-catalog-v1"}, True),
                                ({"schema": "other"}, False), ([], False)):
            result = monitor.probe(target, 3, self.runner(
                mime="application/json; charset=utf-8", body=json.dumps(document)
            ))
            self.assertEqual(result["available"], valid)

    def test_deadline(self):
        def run(command, **kwargs):
            raise subprocess.TimeoutExpired(command, 12)
        result = monitor.probe(monitor.targets()[0], 3, run)
        self.assertFalse(result["available"])
        self.assertEqual(result["error"], "probe deadline exceeded")

    def test_optional_api_probes_and_all_endpoints_continue(self):
        self.assertEqual(len(monitor.targets()), 3)
        api = monitor.api_origin("https://archive.example/")
        api_targets = monitor.targets(api)[-3:]
        self.assertEqual([row[0] for row in api_targets],
                         ["api_discovery", "api_liveness", "api_readiness"])
        self.assertEqual([row[1] for row in api_targets], [
            "https://archive.example/api/v1",
            "https://archive.example/api/v1/health/live",
            "https://archive.example/api/v1/health/ready",
        ])
        for invalid in ("http://archive.example", "https://user@archive.example",
                        "https://archive.example/admin", "https://archive.example?x=1"):
            with self.assertRaises(argparse.ArgumentTypeError):
                monitor.api_origin(invalid)
        seen = []
        def check(target, threshold):
            seen.append(target[0])
            return {"endpoint": target[0], "available": False,
                    "response_seconds": 0.1, "slow": False}
        results = monitor.monitor(api, 3, check)
        self.assertEqual(len(results), 6)
        self.assertEqual(seen, ["homepage", "catalog", "openapi",
                                "api_discovery", "api_liveness", "api_readiness"])

    def test_api_error_rate_and_latency_summary(self):
        results = [
            {"endpoint": "api_discovery", "available": True,
             "response_seconds": 0.1, "slow": False},
            {"endpoint": "api_liveness", "available": False,
             "response_seconds": 0.4, "slow": False},
            {"endpoint": "api_readiness", "available": True,
             "response_seconds": 0.2, "slow": False},
        ]
        metrics = monitor.api_metrics(results)
        self.assertTrue(metrics["configured"])
        self.assertEqual(metrics["probe_count"], 3)
        self.assertEqual(metrics["error_count"], 1)
        self.assertEqual(metrics["error_rate"], 0.3333)
        self.assertEqual(metrics["slow_count"], 0)
        self.assertEqual(metrics["latency_ms"], {"p50": 200.0, "p95": 400.0, "max": 400.0})

    def test_unconfigured_api_has_no_fabricated_rate(self):
        metrics = monitor.api_metrics([])
        self.assertFalse(metrics["configured"])
        self.assertEqual(metrics["probe_count"], 0)
        self.assertIsNone(metrics["error_rate"])
        self.assertEqual(metrics["latency_ms"], {"p50": None, "p95": None, "max": None})

    def test_api_error_rate_threshold_validation(self):
        for value in (float("nan"), float("inf"), -0.01, 1.01):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                monitor.api_error_rate(value)
        self.assertEqual(monitor.api_error_rate(0.05), 0.05)


    def test_notifications_include_unavailable_and_slow_endpoints(self):
        results = [
            {"endpoint": "homepage", "available": False, "slow": False,
             "error": "HTTP 503", "response_seconds": 0.2},
            {"endpoint": "catalog", "available": True, "slow": True,
             "error": None, "response_seconds": 3.2},
        ]
        expected = [
            {"kind": "public-endpoint-unavailable", "endpoint": "homepage", "error": "HTTP 503"},
            {"kind": "public-endpoint-slow", "endpoint": "catalog", "response_seconds": 3.2},
        ]
        self.assertEqual(monitor.notification_alerts(results), expected)
        with patch.object(monitor, "monitor", return_value=results), \
                patch.object(monitor, "notify_admin") as notify, \
                patch.dict("os.environ", {"ARCHIVE_ADMIN_NOTIFICATION_EMAIL": "operator@example.org"}), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(monitor.main([]), 1)
        notify.assert_called_once_with("public-service", expected,
                                       recipient="operator@example.org", state_path=None,
                                       identity_fields=("kind", "endpoint"))
if __name__ == "__main__":
    unittest.main()
