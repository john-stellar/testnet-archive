"""HTTP and PostgreSQL coverage for reset-qualified public account activity."""

import base64
from contextlib import closing, contextmanager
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
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import public_account_activity as activity

spec = importlib.util.spec_from_file_location(
    "source_inventory_account_api", ROOT / "tools" / "source-inventory-api.py"
)
server_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server_module)


def address(key, muxed=None):
    payload = bytes([12 << 3 if muxed is not None else 6 << 3]) + key
    if muxed is not None:
        payload += muxed.to_bytes(8, "big")
    crc = 0
    for byte in payload:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ (0x1021 if crc & 0x8000 else 0)) & 0xffff
    return base64.b32encode(payload + crc.to_bytes(2, "little")).decode("ascii").rstrip("=")


KEY = bytes(range(32))
ACCOUNT = address(KEY)
OTHER = address(bytes([255]) * 32)
MUXED = address(KEY, 2**64 - 1)
OTHER_MUXED = address(KEY, 0)
OLD, NEW = date(2025, 6, 18), date(2026, 8, 14)


class FakeResult:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows


class FakeConnection:
    def __init__(self):
        self.calls = []
        self.rows = {
            False: [(NEW, 4), (NEW, 3), (OLD, 2)],
            True: [(NEW, 4, 2), (NEW, 4, 0), (NEW, 3, 1), (OLD, 2, 0)],
        }
        self.muxed_rows = {
            False: [(NEW, 4), (OLD, 2)],
            True: [(NEW, 4, 2), (NEW, 4, 0), (OLD, 2, 0)],
        }

    @contextmanager
    def transaction(self):
        yield self

    def execute(self, statement, args=()):
        self.calls.append((statement, args))
        if statement == "SET TRANSACTION READ ONLY":
            return FakeResult([])
        transactions = "account_transaction_activity" in statement
        muxed = "muxed_account_" in statement
        rows = self.muxed_rows[transactions] if muxed else self.rows[transactions]
        if muxed:
            assert args[:2] == (KEY, 2**64 - 1)
        if "reset_date = %s" in statement:
            rows = [row for row in rows if row[0] == args[2 if muxed else 1]]
        if " < " in statement:
            size = 3 if transactions else 2
            position = tuple(args[-size-1:-1])
            if "reset_date = %s" in statement:
                position = (args[2 if muxed else 1], *position[1:])
            rows = [row for row in rows if row < position]
        return FakeResult(rows[:args[-1]])


class FakePool:
    def __init__(self):
        self.db = FakeConnection()

    @contextmanager
    def connection(self):
        yield self.db


class AccountActivityHTTPTest(unittest.TestCase):
    def setUp(self):
        self.pool = FakePool()
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0), server_module.handler(None, None, None, account_pool=self.pool)
        )
        self.port = server.server_port
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def route(self, kind="transactions"):
        return "/api/v1/accounts/" + ACCOUNT + "/activity/" + kind

    def request(self, path, method="GET"):
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=5)) as client:
            client.request(method, path)
            response = client.getresponse()
            data = response.read()
            return response.status, json.loads(data) if data else None, dict(response.getheaders())

    def test_strkey_checksum_and_malformed_addresses(self):
        self.assertEqual(activity.decode_account(ACCOUNT), KEY)
        self.assertEqual(activity.decode_account(MUXED), (KEY, 2**64 - 1))
        self.assertEqual(len(ACCOUNT), 56)
        self.assertEqual(len(MUXED), 69)
        for invalid in (ACCOUNT.lower(), "G" + "A" * 55, "M" + ACCOUNT[1:],
                        ACCOUNT[:-1] + ("A" if ACCOUNT[-1] != "A" else "B"),
                        ACCOUNT + "/"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                activity.decode_account(invalid)

    def test_indexed_pages_tie_breakers_and_read_only_transactions(self):
        for kind, expected in (("transactions", [(NEW, 4, 2), (NEW, 4, 0),
                                                 (NEW, 3, 1), (OLD, 2, 0)]),
                               ("ledgers", [(NEW, 4), (NEW, 3), (OLD, 2)])):
            found, cursor = [], None
            for _ in range(len(expected) + 1):
                path = self.route(kind) + "?limit=1"
                if cursor:
                    path += "&cursor=" + cursor
                status, result, headers = self.request(path)
                self.assertEqual(status, 200)
                self.assertEqual(headers["Cache-Control"], "no-store")
                self.assertEqual(result["kind"], kind)
                self.assertIn("complete reset coverage", result["scope"])
                found.extend(result["activity"])
                cursor = result["next_cursor"]
                if cursor is None:
                    break
            self.assertIsNone(cursor)
            self.assertEqual(
                [(date.fromisoformat(row["reset_date"]), row["ledger_sequence"],
                  *([row["transaction_index"]] if kind == "transactions" else []))
                 for row in found], expected
            )
        self.assertTrue(any(q == "SET TRANSACTION READ ONLY" for q, _ in self.pool.db.calls))
        self.assertTrue(any("account_transaction_activity" in q for q, _ in self.pool.db.calls))
        self.assertTrue(any("account_ledger_activity" in q for q, _ in self.pool.db.calls))


    def test_muxed_accounts_have_exact_identity_and_independent_cursors(self):
        path = "/api/v1/accounts/" + MUXED + "/activity/transactions"
        status, first, _ = self.request(path + "?limit=1")
        self.assertEqual(status, 200)
        self.assertEqual(first["activity"][0]["transaction_index"], 2)
        cursor = first["next_cursor"]
        status, second, _ = self.request(path + "?limit=1&cursor=" + cursor)
        self.assertEqual(status, 200)
        self.assertEqual(second["activity"][0]["transaction_index"], 0)
        self.assertEqual(self.request(self.route() + "?cursor=" + cursor)[0], 400)
        self.assertEqual(self.request(path.replace(MUXED, OTHER_MUXED) +
                                      "?cursor=" + cursor)[0], 400)
        status, ledgers, _ = self.request(path.replace("transactions", "ledgers"))
        self.assertEqual([item["ledger_sequence"] for item in ledgers["activity"]], [4, 2])
        self.assertTrue(any("muxed_id = %s" in query for query, _ in self.pool.db.calls))

    def test_reset_scopes_and_default_route(self):
        path = "/api/v1/accounts/" + ACCOUNT + "/activity?reset=" + OLD.isoformat()
        status, result, _ = self.request(path)
        self.assertEqual(status, 200)
        self.assertEqual(result["activity"], [{"reset_date": OLD.isoformat(),
                                               "ledger_sequence": 2, "transaction_index": 0}])
        self.assertIsNone(result["next_cursor"])
        status, result, _ = self.request(self.route("ledgers") + "?reset=" + NEW.isoformat())
        self.assertEqual([row["ledger_sequence"] for row in result["activity"]], [4, 3])

    def test_reject_invalid_or_cross_scope_cursors(self):
        cursor = self.request(self.route() + "?limit=1")[1]["next_cursor"]
        invalid = [self.route("ledgers") + "?cursor=" + cursor,
                   self.route() + "?reset=" + NEW.isoformat() + "&cursor=" + cursor,
                   "/api/v1/accounts/" + OTHER + "/activity?cursor=" + cursor,
                   self.route() + "?cursor=%25%25%25",
                   self.route() + "?limit=0", self.route() + "?limit=1001",
                   self.route() + "?limit=1&limit=2", self.route() + "?reset=2026-02-30",
                   self.route() + "?unknown=1",
                   self.route() + "?cursor=" + cursor + "&cursor=" + cursor]
        for payload in ([1, ACCOUNT, "transactions", None, NEW.isoformat(), 4, True],
                        [1, ACCOUNT, "transactions", None, NEW.isoformat(), 1, 0],
                        [1, ACCOUNT, "transactions", None, NEW.isoformat(), 4, -1],
                        [1, ACCOUNT, "transactions", None, NEW.isoformat(), 4, 2**32],
                        [1, ACCOUNT, "transactions", None, NEW.isoformat(), 4, 1, 2]):
            token = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
            invalid.append(self.route() + "?cursor=" + token)
        for path in invalid:
            with self.subTest(path=path):
                self.assertEqual(self.request(path)[0], 400)

    def test_empty_unavailable_and_http_contract(self):
        self.pool.db.rows = {False: [], True: []}
        status, result, headers = self.request(self.route())
        self.assertEqual(status, 200)
        self.assertEqual(result["activity"], [])
        self.assertIsNone(result["next_cursor"])
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(self.request(self.route(), "HEAD")[:2], (200, None))
        for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
            status, _, headers = self.request(self.route(), method)
            self.assertEqual(status, 405)
            self.assertEqual(headers["Allow"], "GET, HEAD")
        for path in ("/api/v1/accounts", "/api/v1/accounts/", self.route() + "/",
                     "/api/v1/accounts/" + ACCOUNT + "/private"):
            self.assertEqual(self.request(path)[0], 404)
        self.assertEqual(activity.read_endpoint(None, self.route())[0], 503)
        self.pool.db.execute = lambda *_args, **_kw: (_ for _ in ()).throw(RuntimeError())
        self.assertEqual(self.request(self.route())[0], 503)


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_MIGRATION_DSN"),
                     "PostgreSQL migration service not configured")
class AccountActivityPostgresTest(unittest.TestCase):
    def test_read_real_reset_qualified_account_indexes(self):
        import psycopg
        from psycopg import sql
        from database_migrations import migrate

        with psycopg.connect(os.environ["ARCHIVE_TEST_MIGRATION_DSN"], autocommit=True) as db:
            name = sql.Identifier("account_api_" + uuid4().hex)
            db.execute(sql.SQL("CREATE SCHEMA {}").format(name))
            try:
                db.execute(sql.SQL("SET search_path TO {}").format(name))
                migrate(db)
                for reset, ledger, positions in ((OLD, 2, [0]), (NEW, 4, [0, 2])):
                    db.execute("INSERT INTO account_ledger_activity VALUES (%s,%s,%s)",
                               (reset, ledger, KEY))
                    db.execute("INSERT INTO muxed_account_ledger_activity "
                               "VALUES (%s,%s,%s,%s)", (reset, ledger, KEY, 2**64 - 1))
                    for position in positions:
                        db.execute("INSERT INTO account_transaction_activity VALUES (%s,%s,%s,%s)",
                                   (reset, ledger, position, KEY))
                        db.execute("INSERT INTO muxed_account_transaction_activity "
                                   "VALUES (%s,%s,%s,%s,%s)",
                                   (reset, ledger, position, KEY, 2**64 - 1))

                class Pool:
                    @contextmanager
                    def connection(self):
                        yield db

                pool = Pool()
                path = "/api/v1/accounts/" + ACCOUNT + "/activity/transactions"
                status, first = activity.read_endpoint(pool, path, "limit=1")
                self.assertEqual(status, 200)
                self.assertEqual(first["activity"][0]["transaction_index"], 2)
                status, next_page = activity.read_endpoint(
                    pool, path, "limit=1&cursor=" + first["next_cursor"]
                )
                self.assertEqual(next_page["activity"][0]["transaction_index"], 0)
                status, old = activity.read_endpoint(pool, path, "reset=" + OLD.isoformat())
                self.assertEqual(old["activity"],
                                 [{"reset_date": OLD.isoformat(), "ledger_sequence": 2,
                                   "transaction_index": 0}])
                status, none = activity.read_endpoint(
                    pool, "/api/v1/accounts/" + OTHER + "/activity/ledgers"
                )
                self.assertEqual(none["activity"], [])
                status, muxed = activity.read_endpoint(
                    pool, "/api/v1/accounts/" + MUXED + "/activity/transactions",
                    "reset=" + NEW.isoformat()
                )
                self.assertEqual(status, 200)
                self.assertEqual([row["transaction_index"] for row in muxed["activity"]], [2, 0])
                status, none = activity.read_endpoint(
                    pool, "/api/v1/accounts/" + OTHER_MUXED + "/activity/transactions"
                )
                self.assertEqual(none["activity"], [])
            finally:
                db.execute("SET search_path TO public")
                db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(name))


if __name__ == "__main__":
    unittest.main()
