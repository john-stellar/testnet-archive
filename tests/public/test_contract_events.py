"""Regression tests for the isolated PostgreSQL contract-event API."""

import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import public_contract_events as events


class FakeCursor:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows


class FakeConnection:
    def __init__(self, events_rows, topic_rows):
        self.events_rows = events_rows
        self.topic_rows = topic_rows
        self.queries = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def close(self):
        pass

    def transaction(self):
        return self

    def execute(self, sql, args=None):
        self.queries.append((sql, args))
        if sql.startswith("SET TRANSACTION"):
            return FakeCursor([])
        if "FROM archive_contract_event_topics" in sql:
            return FakeCursor(self.topic_rows)
        return FakeCursor(self.events_rows)


RESET = "2026-08-14"
TOPIC = bytes.fromhex("0000000300000000")
EVENT = bytes.fromhex("0000000000000000")
ROW = (11, RESET, 22, 0, "transaction", 3, 1, None, EVENT)


class PublicContractEventTest(unittest.TestCase):
    def test_strict_query_validation_and_sql_parameterization(self):
        for query in (
            "", "reset=2026-02-30", "reset=" + RESET + "&reset=" + RESET,
            "reset=" + RESET + "&limit=0",
            "reset=" + RESET + "&limit=101",
            "reset=" + RESET + "&after=-1",
            "reset=" + RESET + "&ledger=01",
            "reset=" + RESET + "&stream=diagnostic",
            "reset=" + RESET + "&type=diagnostic",
            "reset=" + RESET + "&anything=1",
            "reset=" + RESET + "&transaction=4294967296",
            "reset=" + RESET + "&event=3%20OR%201%3D1",
        ):
            with self.subTest(query=query):
                with self.assertRaises(ValueError):
                    events.parameters(events.ROUTE, query)
        with self.assertRaises(ValueError):
            events.parameters(events.ROUTE + "/11", "reset=" + RESET)
        with self.assertRaises(ValueError):
            events.parameters(events.ROUTE + "/011", "")
        self.assertIsNone(events.parameters("/api/v1/unknown", ""))
        identifier, filters = events.parameters(
            events.ROUTE, "reset=" + RESET + "&ledger=22&transaction=0"
            "&stream=transaction&type=contract&limit=1&after=10"
        )
        self.assertIsNone(identifier)
        sql, args = events.statement(filters)
        self.assertNotIn(RESET, sql)
        self.assertEqual(args, [RESET, 22, 0, "transaction", 1, 10, 2])

    def test_bounded_pages_exact_topics_and_read_only_transaction(self):
        conn = FakeConnection([ROW, (12, RESET, 22, None, "ledger", 0, 0, None, EVENT)],
                              [(11, 0, TOPIC), (11, 1, TOPIC)])
        status, body = events.read_endpoint(
            "postgresql://fake", events.ROUTE, "reset=" + RESET + "&limit=1",
            connect=lambda dsn: conn,
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["next_after"], 11)
        self.assertEqual(body["events"][0]["event_index"], 3)
        self.assertEqual(body["events"][0]["event_xdr"], EVENT.hex())
        self.assertEqual(body["events"][0]["topics"], [
            {"index": 0, "xdr": TOPIC.hex()}, {"index": 1, "xdr": TOPIC.hex()}
        ])
        self.assertTrue(any("REPEATABLE READ, READ ONLY" in query for query, _ in conn.queries))
        self.assertTrue(any("event_id = ANY(%s)" in query for query, _ in conn.queries))
        self.assertFalse(any("diagnostic" in query.lower() for query, _ in conn.queries))

    def test_details_and_unavailable_database(self):
        self.assertEqual(events.read_endpoint(None, events.ROUTE + "/11")[0], 503)
        self.assertEqual(events.read_endpoint(None, "/api/v1/other")[0], 404)
        conn = FakeConnection([ROW], [])
        status, body = events.read_endpoint(
            "postgresql://fake", events.ROUTE + "/11", connect=lambda dsn: conn
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["event"]["id"], 11)
        self.assertEqual(body["event"]["topics"], [])
        status, body = events.read_endpoint(
            "postgresql://fake", events.ROUTE + "/99",
            connect=lambda dsn: FakeConnection([], []),
        )
        self.assertEqual((status, body["error"]), (404, "Unknown contract event"))

    def test_unavailable_driver_returns_service_unavailable(self):
        with patch.dict(sys.modules, {"psycopg": None}):
            self.assertEqual(events.read_endpoint("configured", events.ROUTE + "/11")[0], 503)

    def test_empty_pages_not_claimed_to_be_historical_absence(self):
        status, body = events.read_endpoint(
            "postgresql://fake", events.ROUTE, "reset=" + RESET,
            connect=lambda dsn: FakeConnection([], []),
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["events"], [])
        self.assertIsNone(body["next_after"])
        self.assertIn("Imported committed", body["scope"])


@unittest.skipUnless(os.getenv("ARCHIVE_INGESTION_TEST_DSN"),
                     "PostgreSQL integration service not configured")
class PostgreSQLContractEventTest(unittest.TestCase):
    def test_real_schema_and_reset_scoped_pagination(self):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        from stellar_sdk import StrKey

        dsn = os.environ["ARCHIVE_INGESTION_TEST_DSN"]
        schema = "public_events_" + uuid4().hex
        address = bytes([1]) * 32
        with psycopg.connect(dsn, autocommit=True) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            try:
                db.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
                migration = next((ROOT / "migrations" / "postgresql").glob(
                    "*-archive-contract-events.sql"))
                db.execute(migration.read_text(encoding="utf-8"))

                def insert(reset, position, stream, index, kind):
                    return db.execute(
                        "INSERT INTO archive_contract_events "
                        "(reset_date, ledger_sequence, transaction_index, event_stream, "
                        "event_index, event_type, contract_id, event_xdr) "
                        "VALUES (%s,22,%s,%s,%s,%s,%s,%s) RETURNING id",
                        (reset, position, stream, index, kind, address, EVENT)
                    ).fetchone()[0]

                first = insert(RESET, 0, "transaction", 3, 1)
                second = insert(RESET, 0, "transaction", 4, 1)
                ledger = insert(RESET, None, "ledger", 0, 0)
                insert("2026-05-15", 0, "transaction", 3, 1)
                for i in (0, 1):
                    db.execute("INSERT INTO archive_contract_event_topics VALUES (%s,%s,%s)",
                               (first, i, TOPIC))
                scoped_dsn = make_conninfo(dsn, options="-csearch_path=" + schema)
                query = "reset=" + RESET + "&contract=" + StrKey.encode_contract(address)
                status, page = events.read_endpoint(scoped_dsn, events.ROUTE, query + "&limit=1")
                self.assertEqual(status, 200)
                self.assertEqual([item["id"] for item in page["events"]], [first])
                self.assertEqual(page["next_after"], first)
                self.assertEqual(page["events"][0]["topics"], [
                    {"index": 0, "xdr": TOPIC.hex()}, {"index": 1, "xdr": TOPIC.hex()}
                ])
                status, page = events.read_endpoint(scoped_dsn, events.ROUTE,
                                                    query + "&after=" + str(first))
                self.assertEqual(status, 200)
                self.assertEqual([item["id"] for item in page["events"]], [second])
                self.assertIsNone(page["next_after"])
                status, page = events.read_endpoint(scoped_dsn, events.ROUTE,
                                                    query + "&stream=ledger&type=system")
                self.assertEqual(status, 200)
                self.assertEqual([item["id"] for item in page["events"]], [ledger])
                status, detail = events.read_endpoint(scoped_dsn, events.ROUTE + "/" + str(first))
                self.assertEqual(status, 200)
                self.assertEqual(detail["event"]["reset_date"], RESET)
                self.assertEqual(detail["event"]["event_xdr"], EVENT.hex())
                self.assertEqual(detail["event"]["event_index"], 3)
                with patch("psycopg.connect", side_effect=psycopg.OperationalError("test")):
                    self.assertEqual(events.read_endpoint(scoped_dsn, events.ROUTE, query)[0], 503)
            finally:
                db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


if __name__ == "__main__":
    unittest.main()
