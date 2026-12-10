"""HTTP coverage of reset-qualified, read-only contract activity endpoints."""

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
import public_contract_activity as activity

spec = importlib.util.spec_from_file_location(
    "public_contract_activity_http", ROOT / "tools" / "public/public-contract-activity-api.py"
)
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)
OLD, NEW = date(2025, 6, 18), date(2025, 8, 14)
ID = b"a" * 32
OTHER = b"b" * 32


def address(identifier):
    checksum = 0
    payload = bytes([16]) + identifier
    for byte in payload:
        checksum ^= byte << 8
        for _ in range(8):
            checksum = ((checksum << 1) ^ (0x1021 if checksum & 0x8000 else 0)) & 0xffff
    import base64
    return base64.b32encode(payload + checksum.to_bytes(2, "little")).decode("ascii").rstrip("=")


ADDRESS = address(ID)
OTHER_ADDRESS = address(OTHER)
ROUTE = f"/api/v1/contracts/{ADDRESS}/activity"


class FakeConnection:
    def __init__(self):
        self.rows = [(NEW, 3, 1, ID), (NEW, 3, 0, ID),
                     (NEW, 2, 0, ID), (OLD, 2, 0, ID),
                     (OLD, 2, 1, OTHER)]
        self.calls = []

    @contextmanager
    def transaction(self):
        yield

    def execute(self, sql, args=()):
        self.calls.append((sql, args))
        if sql == "SET TRANSACTION READ ONLY":
            return self
        assert "OFFSET" not in sql and "LIMIT %s" in sql
        assert "contract_id = %s" in sql
        identity = args[0]
        assert type(identity) is bytes
        tx = "contract_transaction_activity" in sql
        reset = args[1] if "reset_date = %s" in sql else None
        position = None
        if "(reset_date, ledger_sequence, transaction_index) <" in sql:
            position = tuple(args[-4:-1])
        elif "(ledger_sequence, transaction_index) <" in sql:
            position = (reset, *args[-3:-1])
        elif "(reset_date, ledger_sequence) <" in sql:
            position = tuple(args[-3:-1])
        elif "ledger_sequence < %s" in sql:
            position = (reset, args[-2])
        rows = sorted({row[:3] if tx else row[:2] for row in self.rows
                       if row[3] == identity and (reset is None or row[0] == reset)},
                      reverse=True)
        if position is not None:
            rows = [row for row in rows if row < position]
        self.results = rows[:args[-1]]
        return self

    def fetchall(self):
        return self.results


class ContractActivityAPITest(unittest.TestCase):
    def setUp(self):
        self.db = FakeConnection()

        @contextmanager
        def connected(dsn):
            self.assertEqual(dsn, "test-only")
            yield self.db

        mock = patch.object(api, "read_endpoint", side_effect=lambda dsn, path, query:
                            activity.read_endpoint(dsn, path, query, connect=connected))
        mock.start()
        self.addCleanup(mock.stop)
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

    def test_contract_ids_are_canonical_checksum_validated(self):
        self.assertEqual(activity._contract(ADDRESS), ID)
        for invalid in (ADDRESS.lower(), "G" + ADDRESS[1:],
                        ADDRESS[:-1] + ("A" if ADDRESS[-1] != "A" else "B"),
                        "C" + "A" * 55, "", OTHER.hex()):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                activity._contract(invalid)
        self.assertEqual(activity._contract(OTHER_ADDRESS), OTHER)

    def test_transaction_pagination_and_reset_isolation(self):
        cursor = None
        seen = []
        for _ in range(5):
            path = ROUTE + "/transactions?limit=1"
            if cursor is not None:
                path += "&cursor=" + cursor
            status, body, headers = self.request(path)
            self.assertEqual(status, 200)
            self.assertEqual(body["activity_level"], "transactions")
            self.assertEqual(body["contract"], ADDRESS)
            self.assertEqual(headers["Cache-Control"], "no-store")
            seen.extend((x["reset_date"], x["ledger_sequence"], x["transaction_index"])
                        for x in body["activity"])
            cursor = body["next_cursor"]
            if cursor is None:
                break
        self.assertEqual(seen, [(NEW.isoformat(), 3, 1), (NEW.isoformat(), 3, 0),
                                (NEW.isoformat(), 2, 0), (OLD.isoformat(), 2, 0)])
        self.assertTrue(any(q == "SET TRANSACTION READ ONLY" for q, _ in self.db.calls))
        filtered = self.request(ROUTE + "/transactions?reset=" + OLD.isoformat())[1]
        self.assertEqual(len(filtered["activity"]), 1)
        self.assertEqual(filtered["activity"][0]["reset_date"], OLD.isoformat())

    def test_ledger_references_do_not_claim_transaction_activity(self):
        url = ROUTE + "/ledgers?limit=1"
        first = self.request(url)[1]
        self.assertEqual(first["activity"], [{"reset_date": NEW.isoformat(),
                                               "ledger_sequence": 3}])
        self.assertNotIn("transaction_index", first["activity"][0])
        second = self.request(url + "&cursor=" + first["next_cursor"])[1]
        self.assertEqual(second["activity"][0]["ledger_sequence"], 2)
        last = self.request(url + "&cursor=" + second["next_cursor"])[1]
        self.assertEqual(last["activity"][0]["reset_date"], OLD.isoformat())
        self.assertIsNone(last["next_cursor"])
        self.assertEqual(self.request(f"/api/v1/contracts/{OTHER_ADDRESS}/activity/transactions")[1]["activity"],
                         [{"reset_date": OLD.isoformat(), "ledger_sequence": 2, "transaction_index": 1}])

    def test_bad_requests_cannot_reuse_other_scopes(self):
        cursor = self.request(ROUTE + "/transactions?limit=1")[1]["next_cursor"]
        malformed = [
            ROUTE + "/transactions?limit=0",
            ROUTE + "/transactions?limit=1001",
            ROUTE + "/transactions?limit=2&limit=3",
            ROUTE + "/transactions?reset=2025-02-30",
            ROUTE + "/transactions?cursor=!",
            ROUTE + "/transactions?cursor=e30",
            ROUTE + "/transactions?reset=2025-06-18&cursor=" + cursor,
            ROUTE + "/ledgers?cursor=" + cursor,
            f"/api/v1/contracts/{OTHER_ADDRESS}/activity/transactions?cursor=" + cursor,
            ROUTE + "/transactions?unknown=x",
            ROUTE + "/transactions?limit=01",
        ]
        for path in malformed:
            with self.subTest(path=path):
                self.assertEqual(self.request(path)[0], 400)
        self.assertEqual(self.request(ROUTE)[1]["activity_level"], "transactions")
        for path in (ROUTE + "/events", "/api/v1/contracts-extra"):
            self.assertEqual(self.request(path)[0], 404)

    def test_read_only_http_contract(self):
        status, body, headers = self.request(ROUTE + "/transactions", "HEAD")
        self.assertEqual((status, body), (200, None))
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
            status, _, headers = self.request(ROUTE + "/transactions", method)
            self.assertEqual(status, 405)
            self.assertEqual(headers["Allow"], "GET, HEAD")


    def test_shared_public_router_dispatch_and_missing_configuration(self):
        spec = importlib.util.spec_from_file_location(
            "source_inventory_contract_dispatch", ROOT / "tools" / "source-inventory-api.py"
        )
        shared = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(shared)

        def request_shared(server, path):
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as client:
                client.request("GET", path)
                response = client.getresponse()
                return response.status, json.loads(response.read())

        server = ThreadingHTTPServer(("127.0.0.1", 0), shared.handler(
            ROOT / "not-a-database.sqlite3", contract_dsn=None
        ))
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            self.assertEqual(request_shared(server, ROUTE)[0], 503)
            self.assertEqual(request_shared(server, ROUTE + "/ledgers?limit=0")[0], 400)
        finally:
            server.shutdown()
            worker.join()
            server.server_close()

        with patch.object(shared, "contract_endpoint",
                          return_value=(200, {"activity": []})) as endpoint:
            server = ThreadingHTTPServer(("127.0.0.1", 0), shared.handler(
                ROOT / "not-a-database.sqlite3", contract_dsn="test-only"
            ))
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                self.assertEqual(request_shared(server, ROUTE)[0], 200)
                endpoint.assert_called_once_with("test-only", ROUTE, "")
            finally:
                server.shutdown()
                worker.join()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
