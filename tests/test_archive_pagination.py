"""Exercise archive keyset readers against real PostgreSQL and validate inputs."""

from datetime import date
import hashlib
import os
from pathlib import Path
import sys
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from archive_pagination import Cursor, activity_page, ledger_page, transaction_page
from database_migrations import migrate

OLD, NEW = date(2025, 6, 18), date(2025, 8, 14)
ID = b"a" * 32
KEY = "contract:" + ID.hex()


class CursorValidationTest(unittest.TestCase):
    def test_reject_before_database_access(self):
        for limit in (0, 1001, True, "1"):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                ledger_page(None, limit=limit)
        for cursor in (Cursor(("transactions", None, None), (NEW, 2, 0)),
                       Cursor(("ledgers", None, None), (NEW, 0)),
                       Cursor(("ledgers", None, None), (NEW, True)),
                       Cursor(("ledgers", None, None), (NEW, 2**32)),
                       Cursor(("ledgers", None, None), ("2025-08-14", 2))):
            with self.subTest(cursor=cursor), self.assertRaises(ValueError):
                ledger_page(None, cursor=cursor)
        for kind, identity in (("unknown", ID), ("account", b"a"), ("asset", "XLM")):
            with self.assertRaises(ValueError):
                activity_page(None, kind, identity)


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_MIGRATION_DSN"),
                     "PostgreSQL migration service not configured")
class PaginationTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        self.db = psycopg.connect(os.environ["ARCHIVE_TEST_MIGRATION_DSN"], autocommit=True)
        self.addCleanup(self.db.close)
        schema = sql.Identifier("pagination_" + uuid4().hex)
        self.db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.addCleanup(self.db.execute, sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        self.db.execute(sql.SQL("SET search_path TO {}").format(schema))
        migrate(self.db)
        for reset in (OLD, NEW):
            for ledger in (2, 3, 4294967295):
                raw = f"{reset}/{ledger}".encode()
                self.db.execute("INSERT INTO archive_ledger_headers "
                                "(reset_date, ledger_sequence, ledger_hash, previous_ledger_hash, "
                                "close_time, ledger_version, header_xdr) VALUES (%s,%s,%s,%s,0,23,%s)",
                                (reset, ledger, hashlib.sha256(raw).digest(), ID, raw))
                for kind, identity in (("account", ID), ("asset", KEY), ("contract", ID)):
                    self.db.execute("INSERT INTO " + kind + "_ledger_activity VALUES (%s,%s,%s)",
                                    (reset, ledger, identity))
                for index in (0, 1, 4294967295):
                    digest = hashlib.sha256(f"{reset}/{ledger}/{index}".encode()).digest()
                    self.db.execute("INSERT INTO transaction_envelopes VALUES (%s,%s,%s,%s,%s)",
                                    (reset, ledger, index, digest, b"abcd"))
                    if index != 1:
                        self.db.execute("INSERT INTO transaction_results VALUES (%s,%s,%s,%s)",
                                        (reset, ledger, index, b"abcd"))
                    for kind, identity in (("account", ID), ("asset", KEY), ("contract", ID)):
                        self.db.execute("INSERT INTO " + kind + "_transaction_activity "
                                        "VALUES (%s,%s,%s,%s)", (reset, ledger, index, identity))

    def walk(self, reader, size):
        rows, cursor = [], None
        while True:
            page = reader(limit=size, cursor=cursor)
            self.assertLessEqual(len(page.rows), size)
            rows.extend(page.rows)
            if page.next_cursor is None:
                return rows
            self.assertNotEqual(cursor, page.next_cursor)
            cursor = page.next_cursor
            self.assertLess(len(rows), 100)

    def test_ledgers_and_completed_transactions(self):
        positions = [(r, l) for r in (NEW, OLD) for l in (4294967295, 3, 2)]
        for reset in (None, OLD):
            expected = [p for p in positions if reset is None or p[0] == reset]
            for size in (1, 2, 3, 100):
                rows = self.walk(lambda **kw: ledger_page(self.db, reset=reset, **kw), size)
                self.assertEqual([row[:2] for row in rows], expected)
                rows = self.walk(lambda **kw: transaction_page(self.db, reset=reset, **kw), size)
                self.assertEqual([row[:3] for row in rows],
                                 [p + (i,) for p in expected for i in (4294967295, 0)])
        first = ledger_page(self.db, limit=1)
        with self.assertRaises(ValueError):
            ledger_page(self.db, reset=NEW, cursor=first.next_cursor)
        with self.assertRaises(ValueError):
            transaction_page(self.db, cursor=first.next_cursor)

    def test_public_ledger_endpoint_against_postgres(self):
        from contextlib import contextmanager
        from public_ledgers import read_endpoint

        @contextmanager
        def connect(_dsn):
            yield self.db

        def read(path, query=""):
            return read_endpoint("test-only", path, query, connect=connect)

        route = "/api/v1/ledgers"
        status, first = read(route, "reset=" + NEW.isoformat() + "&limit=1")
        self.assertEqual(status, 200)
        self.assertEqual(first["ledgers"][0]["ledger_sequence"], 4294967295)
        self.assertEqual(first["ledgers"][0]["close_time"], "0")
        self.assertNotIn("header_xdr", first["ledgers"][0])
        status, second = read(route, "reset=" + NEW.isoformat() +
                              "&limit=2&cursor=" + first["next_cursor"])
        self.assertEqual(status, 200)
        self.assertEqual([row["ledger_sequence"] for row in second["ledgers"]], [3, 2])
        self.assertIsNone(second["next_cursor"])
        status, detail = read(route + "/" + OLD.isoformat() + "/2")
        self.assertEqual(status, 200)
        import base64
        self.assertEqual(base64.b64decode(detail["ledger"]["header_xdr"]),
                         f"{OLD}/2".encode())
        self.assertEqual(detail["ledger"]["previous_ledger_hash"], ID.hex())
        self.assertEqual(read(route + "/" + OLD.isoformat() + "/4")[0], 404)

    def test_activity_scope_and_tie_breaker(self):
        for kind, identity in (("account", ID), ("asset", KEY), ("contract", ID)):
            for transactions in (True, False):
                read = lambda **kw: activity_page(self.db, kind, identity,
                                                  transactions=transactions, **kw)
                whole = read(limit=100).rows
                self.assertEqual(len(whole), 18 if transactions else 6)
                self.assertEqual(self.walk(read, 1), list(whole))
                self.assertEqual(self.walk(read, 4), list(whole))
                self.assertEqual(self.walk(lambda **kw: read(reset=OLD, **kw), 2),
                                 [row for row in whole if row[0] == OLD])
                cursor = read(limit=1).next_cursor
                with self.assertRaises(ValueError):
                    read(reset=NEW, cursor=cursor)
                other = "native" if kind == "asset" else b"b" * 32
                with self.assertRaises(ValueError):
                    activity_page(self.db, kind, other, transactions=transactions, cursor=cursor)
                self.assertEqual(activity_page(self.db, kind, other).rows, ())

    def test_index_seek_plan(self):
        from archive_pagination import _statement
        columns = ("reset_date", "ledger_sequence", "transaction_index")
        statement, args = _statement("account_transaction_activity", columns, columns,
                                     None, "account_id", ID, (NEW, 3, 1), 2)
        self.assertNotIn("OFFSET", statement)
        self.db.execute("SET enable_seqscan = off")
        plan = "\n".join(row[0] for row in self.db.execute("EXPLAIN " + statement, args))
        self.assertIn("account_transaction_activity_history_idx", plan)
        self.assertIn("Index Cond:", plan)
        self.assertIn("ROW(reset_date, ledger_sequence, transaction_index)", plan)
