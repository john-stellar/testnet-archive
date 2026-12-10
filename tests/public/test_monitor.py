import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import unittest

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

    def test_optional_api_and_all_probes(self):
        self.assertEqual(len(monitor.targets()), 3)
        api = monitor.api_origin("https://archive.example/")
        self.assertEqual(monitor.targets(api)[-1][1], "https://archive.example/api/v1")
        for invalid in ("http://archive.example", "https://user@archive.example",
                        "https://archive.example/admin", "https://archive.example?x=1"):
            with self.assertRaises(argparse.ArgumentTypeError):
                monitor.api_origin(invalid)
        seen = []
        def check(target, threshold):
            seen.append(target[0])
            return {"available": False}
        self.assertEqual(len(monitor.monitor(api, 3, check)), 4)
        self.assertEqual(seen, ["homepage", "catalog", "openapi", "api"])


if __name__ == "__main__":
    unittest.main()
