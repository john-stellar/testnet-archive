"""HTTP regressions for the reset-qualified public ledger API."""

from contextlib import closing, contextmanager
from datetime import date
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import sys
from threading import Thread
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import public_ledgers as ledgers

spec = importlib.util.spec_from_file_location(
    "public_ledger_http", ROOT / "tools" / "public/ledger-api.py"
)
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)
OLD = date(2025, 6, 18)
NEW = date(2025, 8, 14)


class FakeConnection:
    def __init__(self):
        self.rows = [(NEW, 3, bytes([3]) * 32, 123456789, 23, bytes([2]) * 32, b"raw"),
                     (NEW, 2, bytes([2]) * 32, 123456788, 22, bytes([1]) * 32, b"xdr"),
                     (OLD, 2, bytes([4]) * 32, 123456787, 21, bytes(32), b"older")]
        self.calls = []

    @contextmanager
    def transaction(self):
        yield

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        if sql == "SET TRANSACTION READ ONLY":
            return self
        if "WHERE reset_date = %s AND ledger_sequence = %s" in sql:
            reset, sequence = params
            self.results = [row for row in self.rows
                            if row[0] == reset and row[1] == sequence]
            return self
        assert "LIMIT %s" in sql and "OFFSET" not in sql
        limit = params[-1]
        reset = params[0] if "WHERE reset_date = %s" in sql else None
        position = None
        if "ledger_sequence < %s" in sql:
            position = (reset, params[-2])
        elif "(reset_date, ledger_sequence) < (%s, %s)" in sql:
            position = (params[-3], params[-2])
        rows = [row for row in self.rows if reset is None or row[0] == reset]
        self.results = [row[:5] for row in rows
                        if position is None or row[:2] < position][:limit]
        return self

    def fetchone(self):
        return self.results[0] if self.results else None

    def fetchall(self):
        return self.results


class LedgerAPITest(unittest.TestCase):
    def setUp(self):
        self.database = FakeConnection()

        @contextmanager
        def connected(dsn):
            self.assertEqual(dsn, "test-only")
            yield self.database

        self.patcher = patch.object(
            api, "read_endpoint",
            side_effect=lambda dsn, path, query:
            ledgers.read_endpoint(dsn, path, query, connect=connected))
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        server = ThreadingHTTPServer(("127.0.0.1", 0), api.handler("test-only"))
        self.port = server.server_port
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)

    def request(self, path, method="GET"):
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=5)) as client:
            client.request(method, path)
            response = client.getresponse()
            body = response.read()
            return response.status, json.loads(body) if body else None, dict(response.getheaders())

    def test_listing_and_keyset_continuation(self):
        first = self.request("/api/v1/ledgers?limit=1")
        self.assertEqual(first[0], 200)
        self.assertEqual(first[1]["ledgers"][0]["ledger_sequence"], 3)
        self.assertEqual(first[1]["ledgers"][0]["ledger_hash"], "03" * 32)
        self.assertEqual(first[1]["ledgers"][0]["close_time"], "123456789")
        self.assertNotIn("header_xdr", first[1]["ledgers"][0])
        token = first[1]["next_cursor"]
        self.assertIsNotNone(token)
        second = self.request("/api/v1/ledgers?limit=1&cursor=" + token)
        self.assertEqual(second[1]["ledgers"][0]["ledger_sequence"], 2)
        last = self.request("/api/v1/ledgers?limit=1&cursor=" + second[1]["next_cursor"])
        self.assertEqual(last[1]["ledgers"][0]["reset_date"], OLD.isoformat())
        self.assertIsNone(last[1]["next_cursor"])
        self.assertTrue(any(query == "SET TRANSACTION READ ONLY"
                            for query, _ in self.database.calls))

    def test_reset_filter_and_exact_detail(self):
        listing = self.request("/api/v1/ledgers?reset=" + OLD.isoformat())
        self.assertEqual([x["reset_date"] for x in listing[1]["ledgers"]],
                         [OLD.isoformat()])
        detail = self.request("/api/v1/ledgers/" + NEW.isoformat() + "/2")
        self.assertEqual(detail[0], 200)
        self.assertEqual(detail[2]["Cache-Control"], "public, max-age=300, must-revalidate")
        self.assertEqual(self.request("/api/v1/ledgers/" + NEW.isoformat() + "/2", "HEAD")[2]["Cache-Control"],
                         detail[2]["Cache-Control"])
        self.assertEqual(listing[2]["Cache-Control"], "no-store")
        self.assertEqual(detail[1]["ledger"]["previous_ledger_hash"], "01" * 32)
        import base64
        self.assertEqual(base64.b64decode(detail[1]["ledger"]["header_xdr"]), b"xdr")
        missing = self.request("/api/v1/ledgers/" + OLD.isoformat() + "/3")
        self.assertEqual(missing[0], 404)
        self.assertEqual(missing[2]["Cache-Control"], "no-store")
        self.assertIn("not present", missing[1]["error"])

    def test_reject_untrusted_parameters_and_cursor_scopes(self):
        cursor = self.request("/api/v1/ledgers?limit=1")[1]["next_cursor"]
        invalid = [
            "/api/v1/ledgers?limit=0",
            "/api/v1/ledgers?limit=1001",
            "/api/v1/ledgers?limit=1&limit=2",
            "/api/v1/ledgers?reset=2025-02-30",
            "/api/v1/ledgers?reset=" + OLD.isoformat() + "&cursor=" + cursor,
            "/api/v1/ledgers?cursor=e30",
            "/api/v1/ledgers?cursor=!",
            "/api/v1/ledgers/2025-08-14/02",
            "/api/v1/ledgers/2025-08-14/0",
            "/api/v1/ledgers/2025-08-14/4294967296",
            "/api/v1/ledgers/2025-08-14/2?limit=1",
            "/api/v1/ledgers/invalid/2",
        ]
        for url in invalid:
            with self.subTest(url=url):
                self.assertEqual(self.request(url)[0], 400)

    def test_main_uses_runtime_libpq_configuration(self):
        with patch.object(sys, "argv", ["ledger-api.py"]), \
                patch.object(api, "handler") as handler, \
                patch.object(api, "PublicHTTPServer") as server:
            api.main()
        handler.assert_called_once_with("")
        server.assert_called_once_with(("127.0.0.1", 8081), handler.return_value)
        server.return_value.__enter__.return_value.serve_forever.assert_called_once_with()

    def test_missing_database_configuration_is_unavailable(self):
        self.assertEqual(ledgers.read_endpoint(None, ledgers.ROUTE)[0], 503)

    def test_http_contract(self):
        self.assertEqual(self.request("/api/v1/ledgers-extra")[0], 404)
        status, body, headers = self.request("/api/v1/ledgers", "HEAD")
        self.assertEqual((status, body), (200, None))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
            status, _, headers = self.request("/api/v1/ledgers", method)
            self.assertEqual(status, 405)
            self.assertEqual(headers["Allow"], "GET, HEAD")


if __name__ == "__main__":
    unittest.main()
