"""Regression coverage for reset-qualified PostgreSQL ledger lookup indexes."""

from tests.database.test_database_migrations import PostgresMigrationFixture
from database_migrations import MIGRATION_DIRECTORY, load_migrations, migrate


class ResetLedgerIndexTest(PostgresMigrationFixture):
    def test_lookup_index_prefixes(self):
        self.assertEqual(migrate(self.connection), [m.version for m in load_migrations()])
        self.assertEqual(migrate(self.connection), [])
        expected = {
            "account_ledger_activity": ("reset_date", "ledger_sequence"),
            "account_transaction_activity": ("reset_date", "ledger_sequence"),
            "asset_ledger_activity": ("reset_date", "ledger_sequence"),
            "asset_transaction_activity": ("reset_date", "ledger_sequence"),
            "contract_ledger_activity": ("reset_date", "ledger_sequence"),
            "contract_transaction_activity": ("reset_date", "ledger_sequence"),
            "diagnostic_events": ("reset_date", "ledger_sequence"),
            "ledger_entry_change_streams": ("reset_date", "ledger_sequence"),
            "ledger_entry_changes": ("reset_date", "ledger_sequence"),
            "archive_ledger_headers": ("reset_date", "ledger_sequence"),
            "transaction_envelopes": ("reset_date", "ledger_sequence"),
            "transaction_results": ("reset_date", "ledger_sequence"),
            "archive_operations": ("reset_date", "ledger_sequence"),
            "archive_operation_results": ("reset_date", "ledger_sequence"),
            "archive_contract_events": ("reset_date", "ledger_sequence"),
            "source_objects": ("source", "reset_date", "first_ledger", "last_ledger"),
            "archival_objects": ("reset_date", "first_ledger", "last_ledger"),
            "archive_coverage_ranges": ("reset_date", "first_ledger", "last_ledger"),
            "import_batches": ("reset_date", "first_ledger", "last_ledger"),
            "archive_verification_results": ("reset_date", "first_ledger", "last_ledger"),
        }
        # Include constraint-backed indexes, and reject partial, invalid, or
        # expression-only indexes as general-purpose lookup coverage.
        indexes = self.connection.execute("""
            SELECT t.relname, i.relname,
                   ARRAY(SELECT pg_get_indexdef(p.indexrelid, n, true)
                         FROM generate_series(1, p.indnkeyatts::integer) AS n
                         ORDER BY n)
            FROM pg_index p
            JOIN pg_class t ON t.oid = p.indrelid
            JOIN pg_namespace s ON s.oid = t.relnamespace
            JOIN pg_class i ON i.oid = p.indexrelid
            JOIN pg_am a ON a.oid = i.relam
            WHERE s.nspname = current_schema() AND a.amname = 'btree'
              AND p.indisvalid AND p.indisready AND p.indpred IS NULL
        """).fetchall()
        for table, prefix in expected.items():
            with self.subTest(table=table):
                self.assertTrue(any(t == table and tuple(cols[:len(prefix)]) == prefix
                                    for t, _, cols in indexes), (table, prefix))

    def test_forward_upgrade_preserves_rows_and_supports_range_lookup(self):
        migrations = load_migrations()
        target = next(m for m in migrations if m.name.endswith("-reset-ledger-indexes.sql"))
        for m in migrations[:target.version - 1]:
            (self.directory / m.name).write_bytes((MIGRATION_DIRECTORY / m.name).read_bytes())
        db = self.connection
        migrate(db, self.directory)
        scan = db.execute("INSERT INTO source_scans (source, observed_at) "
                          "VALUES ('fixture', CURRENT_TIMESTAMP) RETURNING id").fetchone()[0]
        job = db.execute("INSERT INTO import_jobs (scan_id, total_objects) "
                         "VALUES (%s, 3) RETURNING id", (scan,)).fetchone()[0]
        for index, reset, first, last in (
            (0, "2025-06-18", 2, 3),
            (1, "2025-08-14", 2, 3),
            (2, "2025-06-18", 4, 4294967295),
        ):
            db.execute("INSERT INTO import_batches (job_id, total_objects, batch_index, "
                       "reset_date, object_key, first_ledger, last_ledger, size_bytes) "
                       "VALUES (%s, 3, %s, %s, %s, %s, %s, 1)",
                       (job, index, reset, str(index), first, last))
        for reset in ("2025-06-18", "2025-08-14"):
            relative = "FFFFFFFD--2-3.xdr.zst"
            key = reset + "/" + relative
            db.execute("INSERT INTO archival_objects (archive_key, reset_date, relative_key, "
                       "first_ledger, last_ledger, artifact_sha256, size_bytes, network_id, compression) "
                       "VALUES (%s, %s, %s, 2, 3, %s, 1, %s, 'zstd')",
                       (key, reset, relative, "a" * 64, "b" * 64))
            db.execute("INSERT INTO archive_verification_results (archive_key, artifact_sha256, "
                       "reset_date, first_ledger, last_ledger, check_kind, outcome, checked_at, "
                       "verifier_version) VALUES (%s, %s, %s, 2, 3, 'ledger_sequences', "
                       "'passed', CURRENT_TIMESTAMP, 'fixture')", (key, "a" * 64, reset))
        self.assertEqual(migrate(db), [m.version for m in migrations[target.version - 1:]])
        self.assertEqual(migrate(db), [])
        with db.transaction():
            # Force consideration of indexes on this tiny fixture, not a
            # production planner performance assertion.
            db.execute("SET LOCAL enable_seqscan = off")
            for table, index in (
                ("import_batches", "import_batches_reset_range_idx"),
                ("archive_verification_results", "archive_verification_reset_range_idx"),
            ):
                query = ("SELECT first_ledger, last_ledger FROM " + table
                         + " WHERE reset_date = DATE '2025-06-18'"
                         + " AND first_ledger <= 3 AND last_ledger >= 3")
                plan = db.execute("EXPLAIN " + query).fetchall()
                self.assertIn(index, "\n".join(row[0] for row in plan))
                self.assertEqual(db.execute(query).fetchall(), [(2, 3)])
        self.assertEqual(db.execute("SELECT count(*) FROM import_batches").fetchone(), (3,))
        self.assertEqual(db.execute("SELECT count(*) FROM archive_verification_results").fetchone(), (2,))
