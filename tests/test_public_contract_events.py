"""Regression tests for the isolated PostgreSQL contract-event API."""

import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import public_contract_events as events

spec = importlib.util.spec_from_file_location(
    "public_inventory_events", ROOT / "tools" / "source-inventory-api.py"
)
# Source-inventory imports optional external dependencies, so test the
# contract-event service without requiring a live PostgreSQL installation.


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
            "", "?reset=2026-02-30", "?reset=" + RESET + "&reset=" + RESET,
            "?reset=" + RESET + "&limit=0",
            "?reset=" + RESET + "&limit=101",
            "?reset=" + RESET + "&after=-1",
            "?reset=" + RESET + "&ledger=01",
            "?reset=" + RESET + "&stream=diagnostic",
            "?reset=" + RESET + "&type=diagnostic",
            "?reset=" + RESET + "&anything=1",
            "?reset=" + RESET + "&transaction=4294967296",
            "?reset=" + RESET + "&event=3%20OR%201%3D1",
        ):
            with self.subTest(query=query):
                with self.assertRaises(ValueError):
                    events.parameters(events.ROUTE, query)
        with self.assertRaises(ValueError):
            events.parameters(events.ROUTE + "/11", "?reset=" + RESET)
        with self.assertRaises(ValueError):
            events.parameters(events.ROUTE + "/011", "")
        self.assertIsNone(events.parameters("/api/v1/unknown", ""))
        identifier, filters = events.parameters(
            events.ROUTE, "?reset=" + RESET + "&ledger=22&transaction=0"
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
            "postgresql://fake", events.ROUTE, "?reset=" + RESET + "&limit=1",
            connect=lambda dsn: conn,
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["next_after"], 11)
        self.assertEqual(body["events"][0]["event_index"], 3)
        self.assertEqual(body["events"][0]["event_xdr"], EVENT.hex())
        self.assertEqual(body["events"][0]["topics"], [
            {"index": 0, "xdr": TOPIC.hex()}, {"index": 1, "xdr": TOPIC.hex()}
        ])
        self.assertTrue(any("READ ONLY" in query for query, _ in conn.queries))
        self.assertTrue(any("REPEATABLE READ" in query for query, _ in conn.queries))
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

    def test_empty_pages_not_claimed_to_be_historical_absence(self):
        status, body = events.read_endpoint(
            "postgresql://fake", events.ROUTE, "?reset=" + RESET,
            connect=lambda dsn: FakeConnection([], []),
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["events"], [])
        self.assertIsNone(body["next_after"])
        self.assertIn("Imported committed", body["scope"])


if __name__ == "__main__":
    unittest.main()
