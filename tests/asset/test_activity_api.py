"""Public asset activity HTTP and query regression tests."""

from contextlib import closing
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
spec = importlib.util.spec_from_file_location(
    "asset_activity_api", ROOT / "tools" / "asset-activity-api.py")
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)

RESET = "2026-11-13"
OLDER = "2025-06-18"
IDENTIFIER = "ab" * 32
CREDIT = "credit:USD:" + IDENTIFIER
PATH = f"/api/v1/assets/{RESET}/credit/USD/{IDENTIFIER}"


class FakeConnection:
    def __init__(self, records):
        self.records = records
        self.queries = []
        self.rolled_back = False

    def execute(self, sql, args=None):
        self.queries.append((sql, args))
        if args is None:
            return self
        reset, key = args[:2]
        rows = [row for r, k, row in self.records if r == reset and k == key]
        if "transaction_index" not in sql:
            rows = [(row[0],) for row in rows]
        rows = sorted(set(rows), reverse=True)
        if "(ledger_sequence, transaction_index) <" in sql:
            rows = [row for row in rows if row < tuple(args[2:-1])]
        elif "AND ledger_sequence <" in sql:
            rows = [row for row in rows if row[0] < args[2]]
        self.rows = rows[:args[-1]]
        return self

    def fetchall(self):
        return self.rows

    def rollback(self):
        self.rolled_back = True


class AssetActivityTest(unittest.TestCase):
    def setUp(self):
        self.records = [
            (RESET, CREDIT, (4, 0)), (RESET, CREDIT, (4, 2)),
            (RESET, CREDIT, (5, 0)), (OLDER, CREDIT, (100, 0)),
            (RESET, "native", (7, 0)),
            (RESET, "pool:" + IDENTIFIER, (8, 0)),
            (RESET, "contract:" + IDENTIFIER, (9, 0)),
            (RESET, "credit:usd:" + IDENTIFIER, (6, 0)),
        ]
        self.connections = []

        class Session:
            def __enter__(inner):
                connection = FakeConnection(self.records)
                self.connections.append(connection)
                return connection

            def __exit__(inner, *_):
                return False

        self.connect = lambda *args, **kwargs: Session()
        server = ThreadingHTTPServer(("127.0.0.1", 0), api.handler())
        self.port = server.server_port
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def request(self, path, method="GET"):
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=5)) as client:
            client.request(method, path)
            response = client.getresponse()
            data = response.read()
            return response.status, json.loads(data) if data else None, dict(response.getheaders())

    def test_ledger_order_reset_asset_identity_and_cursor(self):
        with patch.object(api, "connect_public", side_effect=self.connect):
            status, first, headers = self.request(PATH + "/ledgers?limit=1")
            self.assertEqual(status, 200)
            self.assertEqual(first["asset_key"], CREDIT)
            self.assertEqual(first["items"], [{"reset_date": RESET, "ledger_sequence": 5}])
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
            second = self.request(PATH + "/ledgers?limit=1&cursor=" + first["next_cursor"])[1]
            self.assertEqual(second["items"], [{"reset_date": RESET, "ledger_sequence": 4}])
            self.assertIsNone(second["next_cursor"])
            self.assertEqual(self.request(PATH.replace(RESET, OLDER) + "/ledgers")[1]["items"][0]["ledger_sequence"], 100)
            self.assertEqual(self.request(PATH.replace("USD", "usd") + "/ledgers")[1]["items"][0]["ledger_sequence"], 6)
            for kind, position in [("native", 7), ("pool/" + IDENTIFIER, 8), ("contract/" + IDENTIFIER, 9)]:
                self.assertEqual(self.request(f"/api/v1/assets/{RESET}/{kind}/ledgers")[1]["items"][0]["ledger_sequence"], position)
        self.assertTrue(all(c.rolled_back for c in self.connections))
        self.assertTrue(all("REPEATABLE READ READ ONLY" in c.queries[0][0] for c in self.connections))
        self.assertTrue(all("reset_date = %s AND asset_key = %s" in c.queries[1][0] for c in self.connections))

    def test_transaction_order_and_cursors_are_scoped(self):
        with patch.object(api, "connect_public", side_effect=self.connect):
            first = self.request(PATH + "/transactions?limit=2")[1]
            self.assertEqual([(r["ledger_sequence"], r["transaction_index"]) for r in first["items"]], [(5, 0), (4, 2)])
            token = first["next_cursor"]
            self.assertTrue(token)
            second = self.request(PATH + "/transactions?cursor=" + token)[1]
            self.assertEqual([(r["ledger_sequence"], r["transaction_index"]) for r in second["items"]], [(4, 0)])
            self.assertIsNone(second["next_cursor"])
            self.assertEqual(self.request(PATH.replace(RESET, OLDER) + "/transactions?cursor=" + token)[0], 400)
            self.assertEqual(self.request(PATH + "/ledgers?cursor=" + token)[0], 400)
            self.assertEqual(self.request(f"/api/v1/assets/{RESET}/native/transactions?cursor=" + token)[0], 400)
            self.assertIn("(ledger_sequence, transaction_index) < (%s, %s)", self.connections[1].queries[1][0])

    def test_validation_empty_readonly_and_failure(self):
        invalid = [
            PATH + "/transactions?limit=0", PATH + "/ledgers?limit=1001",
            PATH + "/ledgers?limit=2&limit=3", PATH + "/ledgers?offset=2",
            PATH + "/ledgers?cursor=!", PATH + "/ledgers?cursor=e30",
            "/api/v1/assets/2026-02-30/native/ledgers",
            f"/api/v1/assets/{RESET}/credit/US-D/{IDENTIFIER}/ledgers",
            f"/api/v1/assets/{RESET}/credit/USD/{IDENTIFIER.upper()}/ledgers",
            f"/api/v1/assets/{RESET}/pool/{IDENTIFIER[:-1]}/ledgers",
            f"/api/v1/assets/{RESET}/native/extra/ledgers",
            f"/api/v1/assets/{RESET}/native/ledgers/",
        ]
        with patch.object(api, "connect_public", side_effect=self.connect):
            for path in invalid:
                with self.subTest(path=path):
                    self.assertEqual(self.request(path)[0], 400)
            self.assertEqual(self.request("/api/v1/unknown")[0], 404)
            self.assertEqual(self.request(PATH + "/unknown")[0], 400)
            self.assertEqual(self.request(PATH.replace("USD", "EUR") + "/ledgers")[1]["items"], [])
            self.assertEqual(self.request(PATH + "/transactions", "HEAD")[:2], (200, None))
            for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
                status, _, headers = self.request(PATH + "/transactions", method)
                self.assertEqual(status, 405)
                self.assertEqual(headers["Allow"], "GET, HEAD")
        with patch.object(api, "connect_public", side_effect=OSError("private connection details")):
            self.assertEqual(self.request(PATH + "/ledgers")[:2], (503, {"error": "Asset activity unavailable"}))

    def test_invalid_database_positions_fail_closed(self):
        connection = FakeConnection([(RESET, CREDIT, (2**32, 0))])
        with self.assertRaises(ValueError):
            api.query_activity(connection, api.parse_request(PATH + "/transactions", ""))
        self.assertTrue(connection.rolled_back)
        for index in (0, 2**32):
            token = api.cursor_encode(RESET, CREDIT, "ledgers", (index,))
            with self.assertRaises(ValueError):
                api.cursor_decode(token, RESET, CREDIT, "ledgers")


if __name__ == "__main__":
    unittest.main()
