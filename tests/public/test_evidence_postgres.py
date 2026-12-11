"""Exercise public evidence SQL against migrated PostgreSQL tables."""
import os
from pathlib import Path
import sys
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from database_migrations import migrate
import public_evidence_api as evidence

DSN = os.environ.get("ARCHIVE_TEST_MIGRATION_DSN")
RESET = "2025-06-18"
OTHER = "2025-08-14"
ARTIFACT = "a" * 64
RELATIVE_KEY = "00000000--2-3.xdr.zst"


@unittest.skipUnless(DSN, "PostgreSQL migration service not configured")
class EvidencePostgresTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        self.schema = "public_evidence_" + uuid4().hex
        self.db = psycopg.connect(DSN, autocommit=True)
        self.addCleanup(self.db.close)
        self.db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.db.execute, sql.SQL("DROP SCHEMA {} CASCADE").format(
            sql.Identifier(self.schema)))
        self.db.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema)))
        migrate(self.db)
        for reset in (RESET, OTHER):
            self.db.execute(
                "INSERT INTO archival_objects "
                "(archive_key, reset_date, relative_key, first_ledger, last_ledger, "
                "artifact_sha256, size_bytes, network_id, compression) "
                "VALUES (%s, %s, %s, 2, 3, %s, 42, %s, 'zstd')",
                (reset + "/" + RELATIVE_KEY, reset, RELATIVE_KEY, ARTIFACT, "c" * 64)
            )

    def connect(self, dsn, **kwargs):
        import psycopg
        return psycopg.connect(dsn, options="-c search_path=" + self.schema,
                               **kwargs)

    def request(self, path, query=""):
        return evidence.read_endpoint(DSN, path, query, connect=self.connect)

    def add_provenance(self, reset, digest):
        self.db.execute(
            "INSERT INTO archive_object_provenance "
            "(manifest_sha256, archive_key, artifact_sha256, source_uri, "
            "captured_at, manifest_schema, verification_scope) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (digest, reset + "/" + RELATIVE_KEY, ARTIFACT,
             "s3://aws-public-blockchain/stellar/ledgers/testnet/" + reset,
             "2025-08-16T00:00:00Z", "stellar-testnet-backref-v1",
             "local byte integrity only; NOT consensus authenticity")
        )

    def add_verification(self, reset=RESET, kind="ledger_sequences", outcome="passed",
                         checked_at="2025-08-16T00:00:00Z", detail=None):
        return self.db.execute(
            "INSERT INTO archive_verification_results "
            "(archive_key, artifact_sha256, reset_date, first_ledger, last_ledger, "
            "check_kind, outcome, checked_at, verifier_version, detail) "
            "VALUES (%s, %s, %s, 2, 3, %s, %s, %s, 'test-v1', %s) RETURNING id",
            (reset + "/" + RELATIVE_KEY, ARTIFACT, reset,
             kind, outcome, checked_at, detail)
        ).fetchone()[0]

    def test_provenance_is_reset_qualified_and_keyset_paginated(self):
        self.add_provenance(RESET, "b" * 64)
        self.add_provenance(OTHER, "d" * 64)
        status, first = self.request(evidence.PROVENANCE_ROUTE, "limit=1")
        self.assertEqual(status, 200)
        self.assertEqual(len(first["observations"]), 1)
        self.assertEqual(first["observations"][0]["reset_date"], RESET)
        self.assertEqual(first["observations"][0]["artifact_sha256"], ARTIFACT)
        self.assertIn("+00:00", first["observations"][0]["captured_at"])
        self.assertIsNotNone(first["next_cursor"])
        status, second = self.request(
            evidence.PROVENANCE_ROUTE, "limit=1&cursor=" + first["next_cursor"]
        )
        self.assertEqual(status, 200)
        self.assertEqual(second["observations"][0]["reset_date"], OTHER)
        self.assertIsNone(second["next_cursor"])
        status, scoped = self.request(evidence.PROVENANCE_ROUTE, "reset=" + RESET)
        self.assertEqual(status, 200)
        self.assertEqual(len(scoped["observations"]), 1)
        with self.assertRaisesRegex(ValueError, "invalid cursor scope"):
            self.request(evidence.PROVENANCE_ROUTE,
                         "reset=" + RESET + "&cursor=" + first["next_cursor"])

    def test_verification_exposes_current_published_coverage_only(self):
        first = self.add_verification(detail="private operator diagnostic")
        self.db.execute(
            "INSERT INTO archive_coverage_ranges "
            "(verification_id, reset_date, first_ledger, last_ledger) "
            "VALUES (%s, %s, 2, 3)", (first, RESET)
        )
        status, before = self.request(evidence.VERIFICATIONS_ROUTE)
        self.assertEqual(status, 200)
        self.assertTrue(before["observations"][0]["current_coverage"])
        self.assertNotIn("detail", before["observations"][0])
        self.add_verification(outcome="failed", checked_at="2025-08-17T00:00:00Z")
        _, after = self.request(evidence.VERIFICATIONS_ROUTE)
        self.assertEqual([item["outcome"] for item in after["observations"]],
                         ["passed", "failed"])
        self.assertFalse(after["observations"][0]["current_coverage"])
        self.assertFalse(after["observations"][1]["current_coverage"])
        later = self.add_verification(checked_at="2025-08-18T00:00:00Z")
        self.db.execute(
            "INSERT INTO archive_coverage_ranges "
            "(verification_id, reset_date, first_ledger, last_ledger) "
            "VALUES (%s, %s, 2, 3)", (later, RESET)
        )
        _, current = self.request(evidence.VERIFICATIONS_ROUTE,
                                  "reset=" + RESET + "&check_kind=ledger_sequences")
        self.assertEqual(len(current["observations"]), 3)
        self.assertEqual([item["current_coverage"] for item in current["observations"]],
                         [False, False, True])
        self.assertNotIn("private operator diagnostic", str(current))
        self.assertEqual(self.request(evidence.VERIFICATIONS_ROUTE, "outcome=failed")[1]
                         ["observations"][0]["outcome"], "failed")

    def test_equal_timestamp_supersession_stays_within_object_and_method(self):
        timestamp = "2025-08-16T00:00:00Z"
        old = self.add_verification(checked_at=timestamp)
        other = self.add_verification(reset=OTHER, checked_at=timestamp)
        for identifier, reset in ((old, RESET), (other, OTHER)):
            self.db.execute(
                "INSERT INTO archive_coverage_ranges "
                "(verification_id, reset_date, first_ledger, last_ledger) "
                "VALUES (%s, %s, 2, 3)", (identifier, reset)
            )
        self.add_verification(kind="byte_integrity", outcome="failed",
                              checked_at=timestamp)
        status, before = self.request(
            evidence.VERIFICATIONS_ROUTE, "check_kind=ledger_sequences"
        )
        self.assertEqual(status, 200)
        self.assertEqual([(item["id"], item["current_coverage"])
                          for item in before["observations"]],
                         [(old, True), (other, True)])

        failed = self.add_verification(outcome="failed", checked_at=timestamp)
        status, first = self.request(
            evidence.VERIFICATIONS_ROUTE, "check_kind=ledger_sequences&limit=2"
        )
        self.assertEqual(status, 200)
        self.assertEqual([(item["id"], item["current_coverage"])
                          for item in first["observations"]],
                         [(old, False), (other, True)])
        self.assertIsNotNone(first["next_cursor"])
        status, second = self.request(
            evidence.VERIFICATIONS_ROUTE,
            "check_kind=ledger_sequences&limit=2&cursor=" + first["next_cursor"]
        )
        self.assertEqual(status, 200)
        self.assertEqual([(item["id"], item["current_coverage"])
                          for item in second["observations"]], [(failed, False)])
        self.assertIsNone(second["next_cursor"])
        self.assertEqual(self.db.execute(
            "SELECT reset_date::text FROM archive_current_coverage ORDER BY reset_date"
        ).fetchall(), [(OTHER,)])

    def test_unattempted_checks_remain_empty_and_unknown(self):
        status, data = self.request(evidence.VERIFICATIONS_ROUTE, "reset=" + OTHER)
        self.assertEqual(status, 200)
        self.assertEqual(data["observations"], [])
        self.assertIn("unknown", data["scope"])


if __name__ == "__main__":
    unittest.main()
