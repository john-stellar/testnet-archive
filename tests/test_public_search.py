"""Regression coverage for bounded, reset-qualified public search endpoints."""

from datetime import date
import base64
import binascii
import os
from pathlib import Path
import sys
import unittest
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import public_search as search

OLD, NEW = date(2025, 6, 18), date(2025, 8, 14)
HASH = bytes.fromhex("ab" * 32)
ACCOUNT = bytes.fromhex("12" * 32)
CONTRACT = bytes.fromhex("34" * 32)


def address(prefix, value, muxed=None):
    data = bytes([{"G": 48, "M": 96, "C": 16}[prefix]]) + value
    if prefix == "M":
        data += muxed.to_bytes(8, "big")
    data += binascii.crc_hqx(data, 0).to_bytes(2, "little")
    return base64.b32encode(data).decode().rstrip("=")


class FakeConnection:
    def __init__(self, rows=()):
        self.rows = rows
        self.statements = []

    def execute(self, query, params=()):
        self.statements.append((query, params))
        return self

    def fetchall(self):
        return self.rows


class PublicSearchValidationTest(unittest.TestCase):
    def test_query_types_and_strict_strkey_checksum(self):
        values = (("2", "ledger"), (HASH.hex().upper(), "transaction"),
                  (address("G", ACCOUNT), "account"),
                  (address("M", ACCOUNT, 0), "account"),
                  (address("M", ACCOUNT, 2**64 - 1), "account"),
                  (address("C", CONTRACT), "contract"),
                  ("native", "asset"),
                  ("credit:USD:" + ACCOUNT.hex(), "asset"))
        for value, kind in values:
            with self.subTest(value=value):
                parsed = search._parameters(search.SEARCH_ROUTE, "q=" + value)
                self.assertEqual(parsed[0], kind)
        self.assertEqual(search._parameters(search.SEARCH_ROUTE, "q=2")[1], "2")
        for invalid in ("", "1", "0", "4294967296", "-2", "2.0", "02",
                        "a" * 63, "G" + "A" * 55, "M" + "A" * 68,
                        "C" + "A" * 55, "native%20OR%201%3D1", "not-an-address"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                search._parameters(search.SEARCH_ROUTE, "q=" + invalid)

    def test_route_and_parameter_validation(self):
        base = search.SEARCH_ROUTE
        self.assertIsNone(search._parameters(base + "/invalid", "q=2"))
        self.assertIsNone(search._parameters(base + "-extra", "q=2"))
        for path, query in ((base, ""), (base, "q=2&q=3"),
                            (base, "q=2&unknown=1"), (base, "q=2&limit=0"),
                            (base, "q=2&limit=101"), (base, "q=2&limit=-1"),
                            (base, "q=2&reset=2026-02-30"),
                            (base + "/transactions", "q=2"),
                            (base + "/accounts", "q=" + address("C", CONTRACT))):
            with self.subTest(path=path, query=query), self.assertRaises(ValueError):
                search._parameters(path, query)

    def test_search_parameter_budget_rejects_oversized_query_before_lookup(self):
        db = FakeConnection()
        with self.assertRaisesRegex(ValueError, "too large"):
            search.read_endpoint(db, search.SEARCH_ROUTE, "q=" + " " * 4096)
        self.assertEqual(db.statements, [])

    def test_keyset_pagination_scoped_to_query_and_reset(self):
        db = FakeConnection([(NEW, 200, 3), (NEW, 100, 2)])
        value = address("G", ACCOUNT)
        status, page = search.read_endpoint(db, search.SEARCH_ROUTE + "/accounts", "q=" + value + "&limit=1")
        self.assertEqual(status, 200)
        self.assertEqual(page["kind"], "account")
        self.assertEqual(page["matches"], [{"reset_date": NEW.isoformat(),
                                             "ledger_sequence": 200, "transaction_index": 3}])
        self.assertTrue(page["next_cursor"])
        self.assertIn("LIMIT %s", db.statements[0][0])
        self.assertEqual(db.statements[0][1], (ACCOUNT, 2))
        token = page["next_cursor"]
        db = FakeConnection([(OLD, 9, 1)])
        status, other = search.read_endpoint(db, search.SEARCH_ROUTE,
                                            "q=" + value + "&limit=1&cursor=" + token)
        self.assertEqual(status, 200)
        self.assertIsNone(other["next_cursor"])
        self.assertIn("(reset_date, ledger_sequence, transaction_index) < (%s, %s, %s)",
                      db.statements[0][0])
        self.assertEqual(db.statements[0][1], (ACCOUNT, NEW, 200, 3, 2))
        for wrong in ("q=2&cursor=" + token,
                      "q=" + value + "&reset=2025-08-14&cursor=" + token,
                      "q=" + address("G", CONTRACT) + "&cursor=" + token,
                      "q=" + value + "&cursor=not-valid"):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                search._parameters(search.SEARCH_ROUTE, wrong)

    def test_hash_and_reset_query_are_parameterized(self):
        db = FakeConnection([(OLD, 3, 0, HASH)])
        status, page = search.read_endpoint(db, search.SEARCH_ROUTE + "/transactions",
                                            "q=" + HASH.hex() + "&reset=" + OLD.isoformat())
        self.assertEqual(status, 200)
        self.assertEqual(page["matches"][0]["hash"], HASH.hex())
        self.assertIn("JOIN transaction_results", db.statements[0][0])
        self.assertIn("reset_date = %s", db.statements[0][0])
        self.assertEqual(db.statements[0][1], (HASH, OLD, 26))
        db = FakeConnection([(NEW, 2, HASH)])
        search.read_endpoint(db, search.SEARCH_ROUTE + "/ledgers", "q=2")
        self.assertEqual(db.statements[0][1], (2, 26))
        self.assertNotIn("OFFSET", db.statements[0][0])

    def test_muxed_and_base_account_use_distinct_indexes(self):
        m = address("M", ACCOUNT, 2**64 - 1)
        db = FakeConnection()
        search.read_endpoint(db, search.SEARCH_ROUTE, "q=" + m)
        self.assertIn("muxed_account_transaction_activity", db.statements[0][0])
        self.assertEqual(db.statements[0][1], (ACCOUNT, 2**64 - 1, 26))
        db = FakeConnection()
        search.read_endpoint(db, search.SEARCH_ROUTE, "q=" + address("G", ACCOUNT))
        self.assertIn("FROM account_transaction_activity", db.statements[0][0])
        self.assertNotIn("muxed_id", db.statements[0][0])


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_MIGRATION_DSN"),
                     "PostgreSQL migration service not configured")
class PublicSearchPostgreSQLTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        from database_migrations import migrate

        self.db = psycopg.connect(os.environ["ARCHIVE_TEST_MIGRATION_DSN"], autocommit=True)
        self.addCleanup(self.db.close)
        schema = sql.Identifier("search_" + uuid4().hex)
        self.db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.addCleanup(self.db.execute, sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        self.db.execute(sql.SQL("SET search_path TO {}").format(schema))
        migrate(self.db)
        for reset in (OLD, NEW):
            for ledger in (2, 3):
                payload = (str(reset) + str(ledger)).encode()
                import hashlib
                self.db.execute(
                    "INSERT INTO archive_ledger_headers VALUES (%s,%s,%s,%s,0,23,%s)",
                    (reset, ledger, hashlib.sha256(payload).digest(), ACCOUNT, payload))
                self.db.execute("INSERT INTO account_ledger_activity VALUES (%s,%s,%s)",
                                (reset, ledger, ACCOUNT))
                self.db.execute("INSERT INTO contract_ledger_activity VALUES (%s,%s,%s)",
                                (reset, ledger, CONTRACT))
                self.db.execute("INSERT INTO asset_ledger_activity VALUES (%s,%s,%s)",
                                (reset, ledger, "native"))
                self.db.execute("INSERT INTO muxed_account_ledger_activity VALUES (%s,%s,%s,%s)",
                                (reset, ledger, ACCOUNT, 0))
                for transaction_index in (0, 1):
                    self.db.execute("INSERT INTO transaction_envelopes VALUES (%s,%s,%s,%s,%s)",
                                    (reset, ledger, transaction_index, HASH if transaction_index == 0
                                     else bytes.fromhex("cd" * 32), b"abcd"))
                    self.db.execute("INSERT INTO transaction_results VALUES (%s,%s,%s,%s)",
                                    (reset, ledger, transaction_index, b"abcd"))
                    self.db.execute("INSERT INTO account_transaction_activity VALUES (%s,%s,%s,%s)",
                                    (reset, ledger, transaction_index, ACCOUNT))
                    self.db.execute("INSERT INTO contract_transaction_activity VALUES (%s,%s,%s,%s)",
                                    (reset, ledger, transaction_index, CONTRACT))
                    self.db.execute("INSERT INTO asset_transaction_activity VALUES (%s,%s,%s,%s)",
                                    (reset, ledger, transaction_index, "native"))
                    self.db.execute("INSERT INTO muxed_account_transaction_activity VALUES (%s,%s,%s,%s,%s)",
                                    (reset, ledger, transaction_index, ACCOUNT, 0))

    def test_search_budget_is_local_and_preserves_stricter_timeout(self):
        self.db.execute("SET statement_timeout = 0")
        with self.db.transaction():
            search.apply_search_budget(self.db)
            self.assertEqual(self.db.execute("SELECT setting FROM pg_settings WHERE "
                                             "name = 'statement_timeout'").fetchone(), ("2000",))
        self.assertEqual(self.db.execute("SHOW statement_timeout").fetchone(), ("0",))
        self.db.execute("SET statement_timeout = '1s'")
        with self.db.transaction():
            search.apply_search_budget(self.db)
            self.assertEqual(self.db.execute("SHOW statement_timeout").fetchone(), ("1s",))
        self.assertEqual(self.db.execute("SHOW statement_timeout").fetchone(), ("1s",))

    def test_all_search_kinds_with_scoped_pagination(self):
        cases = (("ledgers", "2", 2), ("transactions", HASH.hex(), 4),
                 ("accounts", address("G", ACCOUNT), 8),
                 ("accounts", address("M", ACCOUNT, 0), 8),
                 ("contracts", address("C", CONTRACT), 8),
                 ("assets", "native", 8))
        for suffix, query, total in cases:
            with self.subTest(suffix=suffix, query=query):
                rows, cursor = [], None
                while True:
                    qs = "q=" + query + "&limit=1" + ("&cursor=" + cursor if cursor else "")
                    status, page = search.read_endpoint(self.db, search.SEARCH_ROUTE + "/" + suffix, qs)
                    self.assertEqual(status, 200)
                    rows.extend(page["matches"])
                    cursor = page["next_cursor"]
                    if not cursor:
                        break
                    self.assertLess(len(rows), total)
                self.assertEqual(len(rows), total)
                self.assertEqual(rows[0]["reset_date"], NEW.isoformat())
                self.assertEqual(rows[-1]["reset_date"], OLD.isoformat())
                status, scoped = search.read_endpoint(
                    self.db, search.SEARCH_ROUTE, "q=" + query + "&reset=" + OLD.isoformat())
                self.assertEqual(status, 200)
                self.assertTrue(all(row["reset_date"] == OLD.isoformat()
                                    for row in scoped["matches"]))


if __name__ == "__main__":
    unittest.main()
