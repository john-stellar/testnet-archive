"""Contract and HTTP regression tests for public archive statistics."""

import importlib.util
from datetime import date, datetime, timezone
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from threading import Thread
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
import sys
sys.path.insert(0, str(ROOT / "tools"))
spec = importlib.util.spec_from_file_location("archive_statistics_api",
                                             ROOT / "tools" / "archive/archive-statistics-api.py")
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)

COUNTS = (2, 100, 5, 200, 3, 4, 1)


class FakeConnection:
    def __init__(self, rows=(), totals=(5, 3, 4, 1)):
        self.rows = rows
        self.totals = totals
        self.queries = []
        self.rolled_back = False

    def execute(self, statement):
        self.queries.append(statement)
        if "statement_timestamp()" in statement:
            return self
        if "FROM ingested_archive_statistics ORDER" in statement:
            return iter(self.rows)
        return self

    def fetchone(self):
        return (datetime(2026, 12, 7, tzinfo=timezone.utc), *self.totals)

    def rollback(self):
        self.rolled_back = True


class StatisticsTest(unittest.TestCase):
    def test_snapshot_and_reset_records(self):
        connection = FakeConnection(((date(2025, 6, 18), *COUNTS),))
        totals = api.statistics(connection, api.SUMMARY_ROUTE)
        self.assertEqual(totals["schema"], api.SCHEMA)
        self.assertEqual(totals["reset_count"], 1)
        self.assertEqual(totals["totals"], {
            "ledgers": 5, "transactions": 3, "operations": 4,
            "contract_events": 1})
        self.assertTrue(connection.rolled_back)
        self.assertIn("REPEATABLE READ READ ONLY", connection.queries[0])
        resets = api.statistics(FakeConnection(((date(2025, 6, 18), *COUNTS),)),
                                api.RESETS_ROUTE)
        self.assertEqual(resets["resets"][0]["reset_date"], "2025-06-18")
        self.assertEqual(resets["resets"][0]["compressed_bytes"], 100)
        self.assertTrue(resets["as_of"].endswith("+00:00"))

    def test_empty_archive_is_not_unavailable(self):
        result = api.statistics(FakeConnection(totals=(0, 0, 0, 0)), api.SUMMARY_ROUTE)
        self.assertEqual(result["reset_count"], 0)
        self.assertEqual(result["totals"]["ledgers"], 0)
        self.assertEqual(api.statistics(FakeConnection(), api.RESETS_ROUTE)["resets"], [])

    def test_out_of_range_counts_fail_closed_and_rollback(self):
        connection = FakeConnection(((date(2025, 6, 18), 2**53, *COUNTS[1:]),))
        with self.assertRaises(ValueError):
            api.statistics(connection, api.RESETS_ROUTE)
        self.assertTrue(connection.rolled_back)
        with self.assertRaises(ValueError):
            api.statistics(FakeConnection(totals=(2**53, 0, 0, 0)),
                           api.SUMMARY_ROUTE)

    def test_http_routes_methods_and_errors(self):
        class Session:
            def __enter__(self):
                return FakeConnection(((date(2025, 6, 18), *COUNTS),))
            def __exit__(self, *args):
                return False

        server = ThreadingHTTPServer(("127.0.0.1", 0), api.handler(""))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

        def request(path, method="GET"):
            client = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            try:
                client.request(method, path)
                response = client.getresponse()
                data = response.read()
                return response.status, (json.loads(data) if data else None), dict(response.getheaders())
            finally:
                client.close()

        with patch.object(api, "connect_public", return_value=Session()):
            status, body, headers = request(api.SUMMARY_ROUTE)
            self.assertEqual(status, 200)
            self.assertEqual(body["reset_count"], 1)
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(request(api.RESETS_ROUTE)[1]["resets"][0]["ledger_count"], 5)
            self.assertEqual(request(api.SUMMARY_ROUTE, "HEAD")[:2], (200, None))
            self.assertEqual(request(api.SUMMARY_ROUTE + "?reset=2025-06-18")[0], 400)
            self.assertEqual(request("/api/v1/unknown")[0], 404)
            for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
                status, _, headers = request(api.SUMMARY_ROUTE, method)
                self.assertEqual(status, 405)
                self.assertEqual(headers["Allow"], "GET, HEAD")

        with patch.object(api, "connect_public", side_effect=OSError("private location")):
            status, body, _ = request(api.SUMMARY_ROUTE)
            self.assertEqual(status, 503)
            self.assertEqual(body, {"error": "Archive statistics unavailable"})


if __name__ == "__main__":
    unittest.main()
