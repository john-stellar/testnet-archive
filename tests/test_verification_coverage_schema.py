"""Test reset-qualified verification and coverage on PostgreSQL."""
import os
from pathlib import Path
import sys
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from database_migrations import load_migrations, migrate


class VerificationMigrationFilesTest(unittest.TestCase):
    def test_migration_exists(self):
        matches = [m for m in load_migrations()
                   if m.name.endswith("-verification-coverage.sql")]
        self.assertEqual(len(matches), 1)


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_MIGRATION_DSN"),
                     "PostgreSQL migration service not configured")
class VerificationCoverageTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        self.connection = psycopg.connect(
            os.environ["ARCHIVE_TEST_MIGRATION_DSN"], autocommit=True)
        self.addCleanup(self.connection.close)
        schema = sql.Identifier("verification_" + uuid4().hex)
        self.connection.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.addCleanup(self.connection.execute,
                        sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        self.connection.execute(sql.SQL("SET search_path TO {}").format(schema))
        self.assertEqual(migrate(self.connection),
                         [m.version for m in load_migrations()])
        self.assertEqual(migrate(self.connection), [])
        for date in ("2024-01-01", "2024-02-01"):
            relative = "00000000--2-3.xdr.zst"
            self.connection.execute(
                "INSERT INTO archival_objects (archive_key, reset_date, relative_key, "
                "first_ledger, last_ledger, artifact_sha256, size_bytes, network_id, "
                "compression) VALUES (%s,%s,%s,2,3,%s,7,%s,'zstd')",
                (date + "/" + relative, date, relative, "a" * 64, "b" * 64))

    def result(self, date="2024-01-01", **overrides):
        values = dict(archive_key=date + "/00000000--2-3.xdr.zst",
                      artifact_sha256="a" * 64, reset_date=date,
                      first_ledger=2, last_ledger=3, check_kind="ledger_sequences",
                      outcome="passed", checked_at="2024-03-01T00:00:00Z",
                      verifier_version="test-v1")
        values.update(overrides)
        return self.connection.execute(
            "INSERT INTO archive_verification_results (archive_key, artifact_sha256, "
            "reset_date, first_ledger, last_ledger, check_kind, outcome, "
            "checked_at, verifier_version) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
            "RETURNING id", tuple(values.values())).fetchone()[0]

    def coverage(self, result, date="2024-01-01", first=2, last=3):
        self.connection.execute(
            "INSERT INTO archive_coverage_ranges "
            "(verification_id, reset_date, first_ledger, last_ledger) VALUES (%s,%s,%s,%s)",
            (result, date, first, last))

    def current(self):
        return self.connection.execute(
            "SELECT reset_date::text, first_ledger, last_ledger "
            "FROM archive_current_coverage ORDER BY reset_date").fetchall()

    def test_reset_isolation_and_latest_observation(self):
        first = self.result()
        self.coverage(first)
        self.coverage(self.result("2024-02-01"), "2024-02-01")
        self.assertEqual(self.current(), [("2024-01-01", 2, 3), ("2024-02-01", 2, 3)])
        self.result(outcome="failed")
        self.assertEqual(self.current(), [("2024-02-01", 2, 3)])
        self.result(checked_at="2024-02-29T00:00:00Z")
        self.assertEqual(self.current(), [("2024-02-01", 2, 3)])
        self.coverage(self.result(checked_at="2024-03-02T00:00:00Z"))
        self.assertEqual(len(self.current()), 2)
        self.result(outcome="unavailable", checked_at="2024-03-03T00:00:00Z")
        self.assertEqual(self.current(), [("2024-02-01", 2, 3)])
        self.assertEqual(self.connection.execute(
            "SELECT count(*) FROM archive_coverage_ranges").fetchone(), (3,))

    def test_only_matching_successful_sequence_evidence_can_cover(self):
        import psycopg
        passed = self.result()
        failed = self.result(outcome="failed")
        unavailable = self.result(outcome="unavailable")
        byte_only = self.result(check_kind="byte_integrity")
        headers = self.result(check_kind="ledger_header_hashes")
        for args in ((failed,), (unavailable,), (byte_only,), (headers,),
                     (passed, "2024-02-01"), (passed, "2024-01-01", 2, 4),
                     (passed, "2024-01-01", 3, 3)):
            with self.subTest(args=args), self.assertRaises(psycopg.IntegrityError):
                self.coverage(*args)
        self.coverage(passed)
        with self.assertRaises(psycopg.IntegrityError):
            self.coverage(passed)
        for invalid in ({"artifact_sha256": "c" * 64}, {"first_ledger": 3},
                        {"reset_date": "2024-02-01"}, {"outcome": "unknown"},
                        {"checked_at": "infinity"}, {"verifier_version": " "},
                        {"check_kind": "consensus_authenticity"}):
            with self.subTest(invalid=invalid), self.assertRaises(psycopg.IntegrityError):
                self.result(**invalid)
        with self.assertRaises(psycopg.IntegrityError):
            self.connection.execute(
                "DELETE FROM archive_verification_results WHERE id = %s", (passed,))
