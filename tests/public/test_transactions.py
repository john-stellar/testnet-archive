"""Public transaction API regression tests without a PostgreSQL service."""

import base64
from contextlib import closing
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
import public_transactions as tx
from archive_pagination import Cursor, Page

spec = importlib.util.spec_from_file_location(
    "source_inventory_api_transactions", ROOT / "tools" / "source-inventory-api.py"
)
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)

RESET = date(2025, 6, 18)
OTHER = date(2025, 8, 14)
DIGEST = bytes.fromhex("ab" * 32)
ENVELOPE = b"envelope\x00\x00\x00\x00"
RESULT = b"result\x00\x00"


class FakeResult:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class DetailDatabase:
    def __init__(self):
        self.calls = []

    def execute(self, sql, args):
        self.calls.append((sql, args))
        if not ("JOIN transaction_results" in sql
                and "e.reset_date = %s" in sql
                and "e.ledger_sequence = %s" in sql):
            raise AssertionError("Expected a complete reset-qualified SQL join")
        if args[:2] != (RESET, 2):
            return FakeResult(None)
        if "e.transaction_hash = %s" in sql:
            found = args[2] == DIGEST
        else:
            found = args[2] == 0
        return FakeResult((0, memoryview(DIGEST), memoryview(ENVELOPE),
                           memoryview(RESULT)) if found else None)


class TransactionRoutesTest(unittest.TestCase):
    def test_strict_routes_and_parameters(self):
        self.assertIsNone(tx.parameters("/api/v2/transactions"))
        self.assertEqual(tx.parameters(tx.ROUTE), ("list", None, 100, None))
        self.assertEqual(tx.parameters(tx.ROUTE, "reset=2025-06-18&limit=1"),
                         ("list", RESET, 1, None))
        self.assertEqual(tx.parameters(tx.ROUTE + "/2025-06-18/2/0"),
                         ("detail", RESET, 2, 0, None))
        self.assertEqual(tx.parameters(tx.ROUTE + "/2025-06-18/2/" + DIGEST.hex()),
                         ("hash", RESET, 2, DIGEST))
        invalid = [
            (tx.ROUTE, "reset=2025-02-29"),
            (tx.ROUTE, "reset=2025-06-18&reset=2025-08-14"),
            (tx.ROUTE, "unexpected=1"),
            (tx.ROUTE, "limit=0"),
            (tx.ROUTE, "limit=1001"),
            (tx.ROUTE, "limit=+1"),
            (tx.ROUTE, "cursor=invalid"),
            (tx.ROUTE + "/2025-06-18/01/0", ""),
            (tx.ROUTE + "/2025-06-18/2/-1", ""),
            (tx.ROUTE + "/2025-06-18/2/4294967296", ""),
            (tx.ROUTE + "/2025-06-18/2/0", "limit=1"),
            (tx.ROUTE + "/2025-06-18/2/" + DIGEST.hex(), "hash=" + DIGEST.hex()),
            (tx.ROUTE + "/2025-06-18/2", ""),
            (tx.ROUTE + "/2025-06-18/2/0/extra", ""),
            (tx.ROUTE + "/2025-06-18/2/0", "hash=bad"),
        ]
        for path, query in invalid:
            with self.subTest(path=path, query=query), self.assertRaises(ValueError):
                tx.parameters(path, query)

    def test_cursor_is_canonical_scoped_and_bounded(self):
        cursor = Cursor(("transactions", RESET, None), (RESET, 4294967295, 0))
        token = tx.encode_cursor(cursor)
        self.assertEqual(tx.decode_cursor(token, RESET), cursor)
        self.assertNotIn("=", token)
        with self.assertRaises(ValueError):
            tx.decode_cursor(token, OTHER)
        with self.assertRaises(ValueError):
            tx.decode_cursor(token, None)
        for data in (
            [1, None, "2025-06-18", True, 0],
            [1, None, "2025-06-18", 1, 0],
            [1, None, "2025-06-18", 2, -1],
            [1, "2025-08-14", "2025-08-14", 2, 0],
            [2, None, "2025-06-18", 2, 0],
        ):
            token = base64.urlsafe_b64encode(
                json.dumps(data, separators=(",", ":")).encode()
            ).decode().rstrip("=")
            with self.subTest(data=data), self.assertRaises(ValueError):
                tx.decode_cursor(token, None)
        with self.assertRaises(ValueError):
            tx.decode_cursor("a" * 300, None)

    def test_listing_uses_indexed_reader_and_never_exposes_xdr(self):
        cursor = Cursor(("transactions", None, None), (RESET, 2, 0))
        first_page = Page(((OTHER, 3, 1, DIGEST),), cursor)
        with patch.object(tx, "transaction_page", return_value=first_page) as reader:
            status, response = tx.read_endpoint(object(), tx.ROUTE, "limit=1")
        self.assertEqual(status, 200)
        reader.assert_called_once_with(reader.call_args.args[0], reset=None,
                                       limit=1, cursor=None)
        item = response["transactions"][0]
        self.assertEqual(item["transaction_hash"], DIGEST.hex())
        self.assertEqual(item["transaction_index"], 1)
        self.assertEqual(item["reset_date"], OTHER.isoformat())
        self.assertEqual(item["reference"],
                         "transaction.html#reset=2025-08-14&ledger=3&hash=" + DIGEST.hex())
        self.assertNotIn("envelope_xdr", item)
        self.assertNotIn("result_xdr", item)
        token = response["next_cursor"]
        with patch.object(tx, "transaction_page", return_value=Page((), None)) as reader:
            status, last = tx.read_endpoint(object(), tx.ROUTE, "cursor=" + token)
        self.assertEqual((status, last["transactions"], last["next_cursor"]),
                         (200, [], None))
        self.assertEqual(reader.call_args.kwargs["cursor"], cursor)

    def test_detail_requires_complete_pair_and_preserves_bytes(self):
        db = DetailDatabase()
        path = tx.ROUTE + "/2025-06-18/2/0"
        status, payload = tx.read_endpoint(db, path, "hash=" + DIGEST.hex())
        self.assertEqual(status, 200)
        record = payload["transaction"]
        self.assertEqual(base64.b64decode(record["envelope_xdr"]), ENVELOPE)
        self.assertEqual(base64.b64decode(record["result_xdr"]), RESULT)
        self.assertEqual(record["transaction_hash"], DIGEST.hex())
        self.assertEqual(db.calls[-1][1], (RESET, 2, 0))
        status, record_by_hash = tx.read_endpoint(
            db, tx.ROUTE + "/2025-06-18/2/" + DIGEST.hex()
        )
        self.assertEqual(status, 200)
        self.assertEqual(record_by_hash["transaction"], record)
        self.assertEqual(db.calls[-1][1], (RESET, 2, DIGEST))
        for bad in (tx.ROUTE + "/2025-08-14/2/0",
                    tx.ROUTE + "/2025-06-18/3/0",
                    tx.ROUTE + "/2025-06-18/2/1"):
            self.assertEqual(tx.read_endpoint(db, bad)[0], 404)
        self.assertEqual(tx.read_endpoint(db, path, "hash=" + "cd" * 32)[0], 404)
        self.assertIn("does not establish missing", tx.SCOPE)

    def test_unconfigured_is_unavailable_not_empty(self):
        self.assertEqual(tx.read_endpoint(None, tx.ROUTE)[0], 503)
        with self.assertRaises(ValueError):
            tx.read_endpoint(None, tx.ROUTE, "limit=0")

    def test_http_get_head_methods_and_error_isolation(self):
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0), api.handler(Path("/nonexistent-source-catalog"))
        )
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

        def request(path, method="GET"):
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as con:
                con.request(method, path)
                response = con.getresponse()
                data = response.read()
                return response.status, json.loads(data) if data else None, dict(response.getheaders())

        self.assertEqual(request(tx.ROUTE)[0], 503)
        with patch.object(api, "transaction_response",
                          side_effect=lambda dsn, path, query: tx.read_endpoint(
                              DetailDatabase(), path, query)):
            status, payload, headers = request(tx.ROUTE + "/2025-06-18/2/0")
            self.assertEqual(status, 200)
            self.assertEqual(payload["transaction"]["transaction_index"], 0)
            self.assertEqual(headers["Cache-Control"], "public, max-age=300, must-revalidate")
            self.assertEqual(request(tx.ROUTE + "/2025-06-18/2/" + DIGEST.hex())[2]["Cache-Control"],
                             headers["Cache-Control"])
            self.assertEqual(request(tx.ROUTE + "/2025-06-18/2/1")[2]["Cache-Control"], "no-store")
            self.assertEqual(request(tx.ROUTE + "/2025-06-18/2/0", "HEAD")[2]["Cache-Control"],
                             headers["Cache-Control"])
            self.assertEqual(request(tx.ROUTE + "/2025-06-18/2/0", "POST")[2]["Cache-Control"],
                             "no-store")
            self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")
            self.assertEqual(request(tx.ROUTE + "/2025-06-18/2/0", "HEAD")[:2],
                             (200, None))
            self.assertEqual(request(tx.ROUTE + "/2025-06-18/2/0", "POST")[0], 405)
            self.assertEqual(request(tx.ROUTE, "POST")[0], 405)
            self.assertEqual(request(tx.ROUTE + "/2025-06-18/2/0/extra")[0], 400)
        self.assertEqual(request("/api/v2/transactions")[0], 404)


if __name__ == "__main__":
    unittest.main()
