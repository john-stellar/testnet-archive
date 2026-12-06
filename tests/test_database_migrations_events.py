"""Exercise the archive event schema against the real PostgreSQL migration runner."""

import os
from pathlib import Path
import sys
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from database_migrations import load_migrations, migrate


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_MIGRATION_DSN"),
                     "PostgreSQL migration service not configured")
class ContractEventMigrationTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        self.connection = psycopg.connect(
            os.environ["ARCHIVE_TEST_MIGRATION_DSN"], autocommit=True)
        self.addCleanup(self.connection.close)
        schema = sql.Identifier("events_" + uuid4().hex)
        self.connection.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.addCleanup(self.connection.execute,
                        sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        self.connection.execute(sql.SQL("SET search_path TO {}").format(schema))
        versions = [row.version for row in load_migrations()]
        self.assertEqual(migrate(self.connection), versions)
        self.assertEqual(migrate(self.connection), [])

    def event(self, **changes):
        fields = dict(reset_date="2025-01-01", ledger_sequence=2,
                      transaction_index=0, event_stream="transaction",
                      event_index=0, event_type=1, contract_id=b"c" * 32,
                      in_successful_contract_call=None, event_xdr=b"\x00" * 8)
        fields.update(changes)
        return self.connection.execute(
            "INSERT INTO archive_contract_events "
            "(reset_date, ledger_sequence, transaction_index, event_stream, "
            "event_index, event_type, contract_id, in_successful_contract_call, event_xdr) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            tuple(fields.values())).fetchone()[0]

    def topic(self, event_id, index, payload):
        self.connection.execute(
            "INSERT INTO archive_contract_event_topics VALUES (%s,%s,%s)",
            (event_id, index, payload))

    def test_positions_and_exact_payloads(self):
        payload = b"\x00\xff\x00\x01" * 2048
        first = self.event(event_xdr=payload)
        self.event(reset_date="2025-02-01", event_xdr=payload)
        self.event(event_index=1, event_xdr=payload)
        self.event(event_stream="diagnostic", in_successful_contract_call=False,
                   event_type=2, contract_id=None)
        self.event(event_stream="ledger", transaction_index=None, contract_id=None)
        self.topic(first, 0, payload)
        self.topic(first, 1, payload)
        self.assertEqual(self.connection.execute(
            "SELECT event_xdr FROM archive_contract_events WHERE id=%s",
            (first,)).fetchone(), (payload,))
        self.assertEqual(self.connection.execute(
            "SELECT topic_index, topic_xdr FROM archive_contract_event_topics "
            "WHERE event_id=%s ORDER BY topic_index", (first,)).fetchall(),
            [(0, payload), (1, payload)])
        self.assertEqual(self.connection.execute(
            "SELECT count(*) FROM archive_contract_events").fetchone(), (5,))

    def test_integrity_constraints(self):
        import psycopg
        first = self.event()
        self.event(event_stream="ledger", transaction_index=None)
        for changes in ({}, {"ledger_sequence": 1}, {"ledger_sequence": 4294967296},
                        {"transaction_index": -1}, {"transaction_index": None},
                        {"event_stream": "ledger"}, {"event_stream": "unknown"},
                        {"event_stream": "ledger", "transaction_index": None},
                        {"event_stream": "diagnostic"},
                        {"in_successful_contract_call": False}, {"event_index": -1},
                        {"event_index": 4294967296}, {"event_type": -1},
                        {"contract_id": b"short"}, {"event_xdr": b""},
                        {"event_xdr": b"abcde"}):
            with self.subTest(changes=changes):
                with self.assertRaises(psycopg.IntegrityError):
                    self.event(**changes)
        self.topic(first, 0, b"\x00" * 4)
        for args in ((first, 0, b"\x00" * 4), (first, -1, b"\x00" * 4),
                     (first, 4294967296, b"\x00" * 4),
                     (first, 1, b""), (first, 1, b"abc"),
                     (first + 100000, 0, b"\x00" * 4)):
            with self.subTest(args=args):
                with self.assertRaises(psycopg.IntegrityError):
                    self.topic(*args)
        with self.assertRaises(psycopg.IntegrityError):
            self.connection.execute(
                "DELETE FROM archive_contract_events WHERE id=%s", (first,))

    def test_event_and_topics_roll_back_together(self):
        import psycopg
        with self.assertRaises(psycopg.IntegrityError):
            with self.connection.transaction():
                event_id = self.event()
                self.topic(event_id, 0, b"\x00" * 4)
                self.topic(event_id, 0, b"\x00" * 4)
        for table in ("archive_contract_events", "archive_contract_event_topics"):
            self.assertEqual(self.connection.execute(
                "SELECT count(*) FROM " + table).fetchone(), (0,))
