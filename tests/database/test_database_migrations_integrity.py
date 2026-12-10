"""Cross-reset relational invariants against the full PostgreSQL schema.

Synthetic SQL payloads test identity and constraints, not XDR validity.
"""
from datetime import date
from hashlib import sha256

from tests.database.test_database_migrations import PostgresMigrationFixture
from database_migrations import load_migrations, migrate


OLD = date(2025, 6, 18)
NEW = date(2025, 8, 14)
KEY = bytes(range(32))
MAX_LEDGER = 2**32 - 1
MUXED = 2**64 - 1


class ArchiveIntegrityTest(PostgresMigrationFixture):
    def setUp(self):
        super().setUp()
        self.assertEqual(migrate(self.connection), [m.version for m in load_migrations()])
        self.assertEqual(migrate(self.connection), [])

    def test_header_identity_and_result_join_across_resets(self):
        from psycopg.errors import ForeignKeyViolation, UniqueViolation

        db = self.connection
        header = b"synthetic header"
        header_sql = (
            "INSERT INTO archive_ledger_headers "
            "(reset_date, ledger_sequence, ledger_hash, previous_ledger_hash, "
            "close_time, ledger_version, header_xdr) VALUES (%s,%s,%s,%s,0,23,%s)"
        )
        envelope_sql = (
            "INSERT INTO transaction_envelopes "
            "(reset_date, ledger_sequence, transaction_index, transaction_hash, envelope_xdr) "
            "VALUES (%s,%s,0,%s,%s)"
        )
        result_sql = (
            "INSERT INTO transaction_results "
            "(reset_date, ledger_sequence, transaction_index, result_xdr) VALUES (%s,%s,0,%s)"
        )
        digest = sha256(header).digest()
        for reset in (OLD, NEW):
            db.execute(header_sql, (reset, MAX_LEDGER, digest, KEY, header))
        with self.assertRaises(UniqueViolation):
            db.execute(header_sql, (OLD, MAX_LEDGER - 1, digest, KEY, header))
        with self.assertRaises(UniqueViolation):
            db.execute(header_sql, (OLD, MAX_LEDGER, digest, KEY, header))

        db.execute(envelope_sql, (OLD, MAX_LEDGER, KEY, b"old!"))
        db.execute(result_sql, (OLD, MAX_LEDGER, b"res1"))
        # A parent with the identical position and hash in another reset
        # must not satisfy the result's foreign key.
        with self.assertRaises(ForeignKeyViolation):
            db.execute(result_sql, (NEW, MAX_LEDGER, b"res2"))
        db.execute(envelope_sql, (NEW, MAX_LEDGER, KEY, b"new!"))
        db.execute(result_sql, (NEW, MAX_LEDGER, b"res2"))
        with self.assertRaises(UniqueViolation):
            db.execute(result_sql, (NEW, MAX_LEDGER, b"res3"))
        with self.assertRaises(ForeignKeyViolation):
            db.execute("UPDATE transaction_envelopes SET ledger_sequence = %s "
                       "WHERE reset_date = %s", (MAX_LEDGER - 1, OLD))
        with self.assertRaises(ForeignKeyViolation):
            db.execute("DELETE FROM transaction_envelopes WHERE reset_date = %s", (NEW,))
        query = (
            "SELECT e.reset_date, e.envelope_xdr, r.result_xdr "
            "FROM archive_ledger_headers h JOIN transaction_envelopes e "
            "USING (reset_date, ledger_sequence) JOIN transaction_results r "
            "USING (reset_date, ledger_sequence, transaction_index) "
            "WHERE h.ledger_hash = %s AND e.transaction_hash = %s ORDER BY e.reset_date"
        )
        self.assertEqual(db.execute(query, (digest, KEY)).fetchall(),
                         [(OLD, b"old!", b"res1"), (NEW, b"new!", b"res2")])
        # Deleting the child permits deletion of only that reset's parent.
        db.execute("DELETE FROM transaction_results WHERE reset_date = %s", (OLD,))
        db.execute("DELETE FROM transaction_envelopes WHERE reset_date = %s", (OLD,))
        self.assertEqual(db.execute(query, (digest, KEY)).fetchall(),
                         [(NEW, b"new!", b"res2")])

    def test_muxed_transaction_requires_both_parents_in_same_reset(self):
        from psycopg.errors import ForeignKeyViolation, UniqueViolation

        db = self.connection
        ledger = "INSERT INTO account_ledger_activity VALUES (%s,2,%s)"
        tx = "INSERT INTO account_transaction_activity VALUES (%s,2,0,%s)"
        muxed = "INSERT INTO muxed_account_ledger_activity VALUES (%s,2,%s,%s)"
        child = "INSERT INTO muxed_account_transaction_activity VALUES (%s,2,0,%s,%s)"
        for reset in (OLD, NEW):
            db.execute(ledger, (reset, KEY))
        # Neither reset has both prerequisites, even though each exists
        # somewhere in the database.
        db.execute(tx, (OLD, KEY))
        db.execute(muxed, (NEW, KEY, MUXED))
        for reset in (OLD, NEW):
            with self.subTest(reset=reset), self.assertRaises(ForeignKeyViolation):
                db.execute(child, (reset, KEY, MUXED))
        db.execute(muxed, (OLD, KEY, MUXED))
        db.execute(tx, (NEW, KEY))
        for reset in (OLD, NEW):
            db.execute(child, (reset, KEY, MUXED))
            with self.assertRaises(UniqueViolation):
                db.execute(child, (reset, KEY, MUXED))
            for table in ("account_transaction_activity", "muxed_account_ledger_activity"):
                with self.subTest(table=table, reset=reset), self.assertRaises(ForeignKeyViolation):
                    db.execute("DELETE FROM " + table + " WHERE reset_date = %s", (reset,))
        db.execute("DELETE FROM muxed_account_transaction_activity WHERE reset_date = %s", (OLD,))
        db.execute("DELETE FROM muxed_account_ledger_activity WHERE reset_date = %s", (OLD,))
        db.execute("DELETE FROM account_transaction_activity WHERE reset_date = %s", (OLD,))
        self.assertEqual(db.execute(
            "SELECT reset_date, muxed_id FROM muxed_account_transaction_activity"
        ).fetchall(), [(NEW, MUXED)])

    def test_nullable_event_identity_and_atomic_reset_rollback(self):
        from psycopg.errors import UniqueViolation

        db = self.connection
        event_sql = (
            "INSERT INTO archive_contract_events "
            "(reset_date, ledger_sequence, transaction_index, event_stream, event_index, "
            "event_type, event_xdr) VALUES (%s,2,NULL,'ledger',0,0,%s) RETURNING id"
        )
        topic_sql = "INSERT INTO archive_contract_event_topics VALUES (%s,0,%s)"
        old_id = db.execute(event_sql, (OLD, b"old!")).fetchone()[0]
        db.execute(topic_sql, (old_id, b"top1"))
        # A duplicate nullable ledger-level position rolls back the entire
        # attempted new-reset transaction without modifying older history.
        with self.assertRaises(UniqueViolation):
            with db.transaction():
                new_id = db.execute(event_sql, (NEW, b"new!")).fetchone()[0]
                db.execute(topic_sql, (new_id, b"top2"))
                db.execute(event_sql, (NEW, b"dup!"))
        query = (
            "SELECT e.reset_date, e.event_xdr, t.topic_xdr "
            "FROM archive_contract_events e JOIN archive_contract_event_topics t "
            "ON e.id = t.event_id ORDER BY e.reset_date"
        )
        self.assertEqual(db.execute(query).fetchall(), [(OLD, b"old!", b"top1")])
        self.assertEqual(db.execute("SELECT count(*) FROM archive_contract_events").fetchone(), (1,))
        with db.transaction():
            new_id = db.execute(event_sql, (NEW, b"new!")).fetchone()[0]
            db.execute(topic_sql, (new_id, b"top2"))
        self.assertNotEqual(old_id, new_id)
        self.assertEqual(db.execute(query).fetchall(),
                         [(OLD, b"old!", b"top1"), (NEW, b"new!", b"top2")])
