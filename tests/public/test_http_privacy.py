"""Check public protocol, request telemetry, and diagnostic privacy with synthetic data."""

from contextlib import closing
from http.client import HTTPConnection
import importlib.util
import logging
from pathlib import Path
import sys
from threading import Event, Thread
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
HTTP_SPEC = importlib.util.spec_from_file_location(
    "public_http", ROOT / "tools" / "public" / "http.py"
)
public_http = importlib.util.module_from_spec(HTTP_SPEC)
HTTP_SPEC.loader.exec_module(public_http)
PublicHTTPHandler = public_http.PublicHTTPHandler
PublicHTTPServer = public_http.PublicHTTPServer
from tools import tool_path

MARKER = "synthetic-private-marker"


class ExampleHandler(PublicHTTPHandler):
    def do_GET(self):
        self.log_error("Diagnostic: %s", MARKER)
        self.send_response(204)
        self.end_headers()

    def do_POST(self):
        self.send_error(400, MARKER, MARKER)

    def do_PUT(self):
        raise RuntimeError(MARKER)


class PublicHTTPPrivacyTest(unittest.TestCase):
    def setUp(self):
        server = PublicHTTPServer(("127.0.0.1", 0), ExampleHandler)
        self.port = server.server_port
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)

    def request(self, method):
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=5)) as conn:
            conn.request(method, "/example?value=" + MARKER,
                         headers={"X-Test-Private": MARKER})
            response = conn.getresponse()
            return response.status, dict(response.getheaders()), response.read()

    def test_protocol_errors_and_request_metrics_are_sanitized(self):
        logger = logging.getLogger("archive.public_http")
        observed = {status: Event() for status in (204, 400)}

        class MetricWaiter(logging.Handler):
            def emit(self, record):
                message = record.getMessage()
                for status, event in observed.items():
                    if f"status={status}" in message:
                        event.set()

        with self.assertLogs("archive.public_http", level="INFO") as captured:
            waiter = MetricWaiter(logging.INFO)
            logger.addHandler(waiter)
            try:
                status, headers, body = self.request("GET")
                self.assertEqual(status, 204)
                self.assertEqual(headers["Server"], "TestnetArchive")
                status, headers, body = self.request("POST")
                self.assertEqual(status, 400)
                self.assertEqual(headers["Server"], "TestnetArchive")
                self.assertNotIn(MARKER.encode(), body)
                self.assertTrue(all(event.wait(1) for event in observed.values()))
            finally:
                logger.removeHandler(waiter)
        output = "\n".join(captured.output)
        self.assertNotIn(MARKER, output)
        self.assertNotIn("/example", output)
        self.assertIn("status=204", output)
        self.assertIn("status=400", output)
        self.assertIn("latency_ms=", output)
        self.assertIn("completed=true", output)

    def test_unexpected_failure_records_incomplete_request_without_details(self):
        from http.client import RemoteDisconnected
        with self.assertLogs("archive.public_http", level="INFO") as captured:
            with self.assertRaises(RemoteDisconnected):
                self.request("PUT")
        output = "\n".join(captured.output)
        self.assertNotIn(MARKER, output)
        self.assertIn("Public HTTP request failed", output)
        self.assertIn("status=500", output)
        self.assertIn("latency_ms=", output)
        self.assertIn("completed=false", output)

    def test_server_enables_info_metrics_when_logging_is_unconfigured(self):
        root = logging.getLogger()
        request_logger = logging.getLogger("archive.public_http")
        original_handlers = root.handlers[:]
        original_root_level = root.level
        original_logger_level = request_logger.level
        try:
            for handler in original_handlers:
                root.removeHandler(handler)
            root.setLevel(logging.WARNING)
            server = PublicHTTPServer(("127.0.0.1", 0), ExampleHandler)
            try:
                self.assertEqual(request_logger.level, logging.INFO)
                self.assertTrue(root.handlers)
                self.assertEqual(root.level, logging.INFO)
            finally:
                server.server_close()
        finally:
            for handler in root.handlers[:]:
                root.removeHandler(handler)
            for handler in original_handlers:
                root.addHandler(handler)
            root.setLevel(original_root_level)
            request_logger.setLevel(original_logger_level)

    def test_all_public_http_handlers_use_shared_boundary(self):
        for name in ("source-inventory-api", "public-ledger-api",
                     "public-contract-activity-api", "asset-activity-api",
                     "archive-statistics-api"):
            with self.subTest(name=name):
                spec = importlib.util.spec_from_file_location(
                    "privacy_" + name, tool_path(name + ".py"))
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                self.assertTrue(issubclass(module.handler(None), PublicHTTPHandler))


if __name__ == "__main__":
    unittest.main()
