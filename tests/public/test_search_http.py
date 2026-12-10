"""HTTP checks for the opt-in read-only public search service."""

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

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
spec = importlib.util.spec_from_file_location(
    "source_inventory_api_search_test", ROOT / "tools" / "source-inventory-api.py"
)
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)


class SearchConnection:
    def __init__(self):
        self.sql = []

    def execute(self, statement, args=()):
        self.sql.append((statement, args))
        return self

    def fetchall(self):
        return [(date(2025, 8, 14), 2, b"\xaa" * 32)]


class SearchPool:
    def __init__(self):
        self.connection_instance = SearchConnection()

    @contextmanager
    def connection(self):
        yield self.connection_instance


class PublicSearchHTTPTest(unittest.TestCase):
    def start(self, pool):
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0), api.handler(Path("/missing-source.sqlite3"), search_pool=pool)
        )
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return server.server_port

    def request(self, port, route, method="GET"):
        with closing(HTTPConnection("127.0.0.1", port, timeout=5)) as connection:
            connection.request(method, route)
            response = connection.getresponse()
            raw = response.read()
            return response.status, json.loads(raw) if raw else None, dict(response.getheaders())

    def test_search_http_read_only_and_bad_queries(self):
        pool = SearchPool()
        port = self.start(pool)
        status, payload, headers = self.request(port, "/api/v1/search/ledgers?q=2")
        self.assertEqual(status, 200)
        self.assertEqual(payload["kind"], "ledger")
        self.assertEqual(payload["matches"][0]["hash"], "aa" * 32)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(pool.connection_instance.sql[0][0], "SET TRANSACTION READ ONLY")
        self.assertIn("set_config('statement_timeout'", pool.connection_instance.sql[1][0])
        self.assertEqual(pool.connection_instance.sql[1][1], (2000, 2000))
        self.assertEqual(self.request(port, "/api/v1/search/ledgers?q=2", "HEAD")[:2], (200, None))
        for route in ("/api/v1/search?q=2&limit=0", "/api/v1/search?q=2&q=3",
                      "/api/v1/search/transactions?q=2"):
            self.assertEqual(self.request(port, route)[0], 400)
        self.assertEqual(self.request(port, "/api/v1/search/bogus?q=2")[0], 404)
        status, _, headers = self.request(port, "/api/v1/search?q=2", "POST")
        self.assertEqual(status, 405)
        self.assertEqual(headers["Allow"], "GET, HEAD")

    def test_missing_public_database_is_unavailable_not_empty(self):
        port = self.start(None)
        status, payload, _ = self.request(port, "/api/v1/search?q=2")
        self.assertEqual(status, 503)
        self.assertEqual(payload["error"]["code"], "unavailable")
        self.assertIn("not configured", payload["error"]["message"])
        self.assertNotIn("matches", payload)


if __name__ == "__main__":
    unittest.main()
