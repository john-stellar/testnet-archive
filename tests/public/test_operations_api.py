"""Public PostgreSQL operation HTTP contract and reset isolation regressions."""

from contextlib import closing
from datetime import date
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import sys
from threading import Thread
import unittest
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import public_operations as operations

spec = importlib.util.spec_from_file_location(
    "public_operations_inventory_service", ROOT / "tools" / "source-inventory-api.py"
)
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)

OLD, NEW = date(2025, 6, 18), date(2025, 8, 14)
HASH = "ab" * 32


class OperationValidationTest(unittest.TestCase):
    def test_bounded_and_scope_bound_cursors(self):
        filters, limit, position = operations._parameters(
            "reset=2025-06-18&ledger=2&type=1&hash=" + HASH.upper() + "&limit=1"
        )
        self.assertEqual((filters, limit, position),
                         ((OLD.isoformat(), 2, 1, HASH, None), 1, None))
        token = operations._cursor_encode(filters, (OLD, 2, 0, 1))
        self.assertEqual(operations._cursor_decode(token, filters), (OLD, 2, 0, 1))
        for query in ("limit=0", "limit=101", "limit=true", "limit=01",
                      "type=-1", "type=2147483648", "reset=2025-02-30",
                      "ledger=2", "ledger=1&reset=2025-06-18",
                      "hash=123", "reset=2025-06-18&reset=2025-08-14",
                      "unknown=1", "cursor=%21", "cursor=" + "A" * 513,
                      "cursor=" + token + "&type=2",
                      "cursor=" + token + "&reset=2025-08-14"):
            with self.subTest(query=query), self.assertRaises(ValueError):
                operations._parameters(query)
        for path in (operations.ROUTE + "/2025-02-30/2/0/0",
                     operations.ROUTE + "/2025-06-18/1/0/0",
                     operations.ROUTE + "/2025-06-18/2/01/0",
                     operations.ROUTE + "/2025-06-18/2/0/-1",
                     operations.ROUTE + "/2025-06-18/2/0/0/",
                     operations.ROUTE + "/2025-06-18/2/0/2147483648"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                operations._route(path)
        self.assertIsNone(operations._route(operations.ROUTE))
        self.assertIs(operations._route("/api/v1/operations-extra"), False)

    def test_url_routing_and_unavailable_storage(self):
        self.assertEqual(operations.read_endpoint("/api/v1/unknown")[0], 404)
        with self.assertRaises(ValueError):
            operations.read_endpoint(operations.ROUTE + "/2025-06-18/2/0/0", "limit=1")
        def unavailable(**kwargs):
            raise OSError("unavailable")
        self.assertEqual(operations.read_endpoint(operations.ROUTE, connect=unavailable)[0], 503)


class OperationHTTPTest(unittest.TestCase):
    def setUp(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0),
                                     api.handler(ROOT / "missing-source.sqlite", operations_enabled=True))
        self.port = server.server_port
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)

    def request(self, path, method="GET"):
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=5)) as connection:
            connection.request(method, path)
            response = connection.getresponse()
            raw = response.read()
            return response.status, json.loads(raw) if raw else None, dict(response.getheaders())

    def test_cache_only_complete_operation_details(self):
        path = operations.ROUTE + "/2025-06-18/2/0/0"
        for result, expected in ((None, "no-store"),
                                 ("ZWZnaA==", "public, max-age=300, must-revalidate")):
            payload = {"operation": {"result_xdr_base64": result}}
            with patch.object(api, "read_operation_endpoint", return_value=(200, payload)):
                for method in ("GET", "HEAD"):
                    self.assertEqual(self.request(path, method)[2]["Cache-Control"], expected)
        with patch.object(api, "read_operation_endpoint", return_value=(503, {"error": "unavailable"})):
            self.assertEqual(self.request(path)[2]["Cache-Control"], "no-store")

    def test_get_head_errors_and_write_rejection(self):
        payload = {"schema": operations.SCHEMA, "operations": [], "next_cursor": None}
        with patch.object(api, "read_operation_endpoint", return_value=(200, payload)) as mocked:
            status, body, headers = self.request(operations.ROUTE + "?limit=2")
            self.assertEqual((status, body), (200, payload))
            self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertEqual(self.request(operations.ROUTE, "HEAD")[:2], (200, None))
            mocked.assert_any_call(operations.ROUTE, "limit=2")
        self.assertEqual(self.request(operations.ROUTE + "?limit=0")[0], 400)
        with patch.object(api, "read_operation_endpoint", side_effect=ValueError("bad")):
            self.assertEqual(self.request(operations.ROUTE)[0], 400)
        for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
            status, _, headers = self.request(operations.ROUTE, method)
            self.assertEqual(status, 405)
            self.assertEqual(headers["Allow"], "GET, HEAD")


@unittest.skipUnless(os.environ.get("ARCHIVE_TEST_MIGRATION_DSN"),
                     "Disposable PostgreSQL migration service unavailable")
class PostgresOperationTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        from database_migrations import migrate
        self.db = psycopg.connect(os.environ["ARCHIVE_TEST_MIGRATION_DSN"], autocommit=True)
        self.addCleanup(self.db.close)
        self.schema = sql.Identifier("operations_" + uuid4().hex)
        self.db.execute(sql.SQL("CREATE SCHEMA {}").format(self.schema))
        self.addCleanup(self.db.execute,
                        sql.SQL("DROP SCHEMA {} CASCADE").format(self.schema))
        self.db.execute(sql.SQL("SET search_path TO {}").format(self.schema))
        migrate(self.db)
        for reset in (OLD, NEW):
            for transaction, operation, kind in ((0, 0, 1), (0, 1, 2), (1, 0, 1)):
                self.db.execute(
                    "INSERT INTO archive_operations "
                    "(reset_date, ledger_sequence, transaction_index, operation_index, "
                    "transaction_hash, operation_type, operation_xdr) "
                    "VALUES (%s, 2, %s, %s, %s, %s, %s)",
                    (reset, transaction, operation, bytes.fromhex(HASH), kind, b"abcd")
                )
        self.db.execute(
            "INSERT INTO archive_operation_results VALUES (%s,2,0,0,-1,%s)",
            (OLD, b"efgh")
        )

    def read(self, path, query=""):
        from contextlib import nullcontext
        return operations.read_endpoint(path, query, connect=lambda **kw: nullcontext(self.db))

    def test_listing_pagination_filtering_and_result_absence(self):
        expected = [(NEW.isoformat(), 1, 0), (NEW.isoformat(), 0, 1),
                    (NEW.isoformat(), 0, 0), (OLD.isoformat(), 1, 0),
                    (OLD.isoformat(), 0, 1), (OLD.isoformat(), 0, 0)]
        seen, cursor = [], None
        while True:
            query = "limit=1" + ("&cursor=" + cursor if cursor else "")
            status, page = self.read(operations.ROUTE, query)
            self.assertEqual(status, 200)
            for item in page["operations"]:
                seen.append((item["reset_date"], item["transaction_index"],
                             item["operation_index"]))
                self.assertNotIn("operation_xdr_base64", item)
            cursor = page["next_cursor"]
            if not cursor:
                break
        self.assertEqual(seen, expected)
        self.assertEqual(len(self.read(operations.ROUTE, "type=2")[1]["operations"]), 2)
        self.assertEqual(len(self.read(operations.ROUTE, "hash=" + HASH)[1]["operations"]), 6)
        self.assertEqual(len(self.read(operations.ROUTE, "reset=" + OLD.isoformat())[1]["operations"]), 3)
        self.assertEqual(self.read(operations.ROUTE, "reset=2024-01-01")[1]["operations"], [])
        self.assertEqual(self.read(operations.ROUTE, "type=999")[1]["operations"], [])

    def test_details_are_exact_and_reset_qualified(self):
        path = operations.ROUTE + "/" + OLD.isoformat() + "/2/0/0"
        status, payload = self.read(path)
        self.assertEqual(status, 200)
        record = payload["operation"]
        self.assertEqual(record["result_code"], -1)
        self.assertEqual(record["operation_xdr_base64"], "YWJjZA==")
        self.assertEqual(record["result_xdr_base64"], "ZWZnaA==")
        self.assertEqual(record["record_id"],
                         "operation.html#reset=2025-06-18&ledger=2&hash=" +
                         HASH + "&position=0&operation=0")
        status, payload = self.read(operations.ROUTE + "/" + NEW.isoformat() + "/2/0/0")
        self.assertEqual(status, 200)
        self.assertIsNone(payload["operation"]["result_code"])
        self.assertIsNone(payload["operation"]["result_xdr_base64"])
        self.assertEqual(self.read(operations.ROUTE + "/2025-06-18/3/0/0")[0], 404)
        self.assertEqual(self.read(operations.ROUTE + "/2025-06-18/2/0/2")[0], 404)

    def test_database_is_not_written_by_api(self):
        before = self.db.execute("SELECT count(*) FROM archive_operations").fetchone()[0]
        self.read(operations.ROUTE, "limit=1")
        self.read(operations.ROUTE + "/2025-06-18/2/0/0")
        self.assertEqual(self.db.execute("SELECT count(*) FROM archive_operations").fetchone()[0],
                         before)


if __name__ == "__main__":
    unittest.main()
