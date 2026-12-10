"""PostgreSQL upgrade and lookup coverage for cross-reset contract event indexes."""

from hashlib import shake_256
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from database_migrations import MIGRATION_DIRECTORY, load_migrations, migrate


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_MIGRATION_DSN"),
                     "PostgreSQL migration service not configured")
class ContractLookupIndexTest(unittest.TestCase):
    def test_upgrade_and_exact_lookup_paths(self):
        import psycopg
        from psycopg import sql

        with psycopg.connect(os.environ["ARCHIVE_TEST_MIGRATION_DSN"],
                             autocommit=True) as db:
            schema = sql.Identifier("contract_lookup_" + uuid4().hex)
            db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
            try:
                db.execute(sql.SQL("SET search_path TO {}").format(schema))
                self.exercise_upgrade(db)
            finally:
                db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))

    def exercise_upgrade(self, db):
        versions = load_migrations()
        target = next(m for m in versions if m.name.endswith("-contract-event-lookup-indexes.sql"))
        # Simulate an already migrated database containing historical events.
        with tempfile.TemporaryDirectory() as folder:
            for migration in versions:
                if migration.version < target.version:
                    shutil.copyfile(MIGRATION_DIRECTORY / migration.name,
                                    Path(folder) / migration.name)
            self.assertEqual(migrate(db, Path(folder)),
                             list(range(1, target.version)))

        address = bytes([1]) * 32
        other = bytes([2]) * 32
        # Large enough to exceed a B-tree's direct index-tuple size.
        topic = shake_256(b"large event topic fixture").digest(8192)
        different = topic[:-1] + bytes([topic[-1] ^ 1])

        def event(reset, ledger, contract, position=0):
            return db.execute(
                "INSERT INTO archive_contract_events "
                "(reset_date, ledger_sequence, transaction_index, event_stream, "
                "event_index, event_type, contract_id, event_xdr) "
                "VALUES (%s,%s,0,'transaction',%s,1,%s,%s) RETURNING id",
                (reset, ledger, position, contract, bytes(8))).fetchone()[0]

        first = event("2025-01-01", 2, address)
        second = event("2025-02-01", 2, address)
        third = event("2025-02-01", 2, address, 1)
        unrelated = event("2025-02-01", 3, other)
        no_contract = event("2025-02-01", 4, None)
        rows = [(first, 0, topic), (first, 2, topic), (second, 1, topic),
                (third, 0, different), (unrelated, 0, topic),
                (no_contract, 0, different)]
        # Selective lookup fixtures prevent a full index scan from winning
        # merely because the matching topic occurs in most rows.
        for position in range(1, 257):
            event_id = event("2025-02-01", 3, other, position)
            rows.append((event_id, 0, position.to_bytes(4, "big")))
        with db.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO archive_contract_event_topics VALUES (%s,%s,%s)", rows)

        self.assertEqual(migrate(db), [m.version for m in versions
                                      if m.version >= target.version])
        self.assertEqual(migrate(db), [])
        self.assertEqual(db.execute(
            "SELECT event_id, topic_index, topic_xdr FROM archive_contract_event_topics "
            "ORDER BY event_id, topic_index").fetchall(), rows)

        contract_query = (
            "SELECT id FROM archive_contract_events WHERE contract_id = %s "
            "ORDER BY reset_date DESC, ledger_sequence DESC, id DESC")
        topic_query = (
            "SELECT event_id, topic_index FROM archive_contract_event_topics "
            "WHERE sha256(topic_xdr) = sha256(%s::bytea) AND topic_xdr = %s "
            "ORDER BY event_id, topic_index")
        self.assertEqual(db.execute(contract_query, (address,)).fetchall(),
                         [(third,), (second,), (first,)])
        self.assertEqual(db.execute(topic_query, (topic, topic)).fetchall(),
                         [(first, 0), (first, 2), (second, 1), (unrelated, 0)])
        self.assertEqual(db.execute(topic_query, (different, different)).fetchall(),
                         [(third, 0), (no_contract, 0)])
        self.assertEqual(db.execute(
            "SELECT e.id, t.topic_index FROM archive_contract_events e "
            "JOIN archive_contract_event_topics t ON t.event_id = e.id "
            "WHERE e.contract_id = %s AND e.reset_date = %s "
            "AND sha256(t.topic_xdr) = sha256(%s::bytea) AND t.topic_xdr = %s",
            (address, "2025-02-01", topic, topic)).fetchall(), [(second, 1)])

        # Check index eligibility rather than timing tiny test tables.
        db.execute("ANALYZE archive_contract_events")
        db.execute("ANALYZE archive_contract_event_topics")
        with db.transaction():
            db.execute("SET LOCAL enable_seqscan = off")
            for query, params, index in (
                (contract_query, (address,), "archive_contract_events_address_history_idx"),
                (topic_query, (topic, topic), "archive_contract_event_topics_any_position_idx"),
            ):
                plan = "\n".join(row[0] for row in db.execute(
                    "EXPLAIN (COSTS OFF) " + query, params))
                self.assertIn(index, plan)
                self.assertIn("Index Cond:", plan)
