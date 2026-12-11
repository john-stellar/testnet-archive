"""Check the time index used by failed-verification monitoring."""

import os
import unittest

from tests.database.test_migrations import PostgresMigrationFixture
from database_migrations import load_migrations, migrate


class VerificationMonitorMigrationFilesTest(unittest.TestCase):
    def test_partial_failure_index_migration_exists(self):
        matches = [migration for migration in load_migrations()
                   if migration.name.endswith("-verification-failure-monitor-index.sql")]
        self.assertEqual(len(matches), 1)
        self.assertIn("ON archive_verification_results (checked_at, id)", matches[0].sql)
        self.assertIn("WHERE outcome = 'failed'", matches[0].sql)


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_MIGRATION_DSN"),
                     "PostgreSQL migration service not configured")
class VerificationMonitorIndexTest(PostgresMigrationFixture):
    def test_failed_observation_query_uses_partial_time_index(self):
        migrations = load_migrations()
        self.assertEqual(migrate(self.connection), [migration.version for migration in migrations])
        self.assertEqual(migrate(self.connection), [])
        definition, predicate = self.connection.execute("""
            SELECT pg_get_indexdef(indexrelid), pg_get_expr(indpred, indrelid)
            FROM pg_index
            WHERE indexrelid = to_regclass('archive_verification_failed_time_idx')
        """).fetchone()
        self.assertIn("(checked_at, id)", definition)
        self.assertIn("outcome", predicate)
        self.assertIn("failed", predicate)
        with self.connection.transaction():
            self.connection.execute("SET LOCAL enable_seqscan = off")
            plan = self.connection.execute("""
                EXPLAIN SELECT id, check_kind, checked_at
                FROM archive_verification_results
                WHERE outcome = 'failed'
                  AND checked_at >= TIMESTAMPTZ '2026-12-10 00:00:00+00'
                  AND checked_at <= TIMESTAMPTZ '2026-12-11 00:00:00+00'
                ORDER BY checked_at, id
                LIMIT 10001
            """).fetchall()
        self.assertIn("archive_verification_failed_time_idx",
                      "\n".join(row[0] for row in plan))
