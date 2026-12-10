"""Synthetic independent evidence exercised through real batch ingestion."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ledger_ingestion as ingestion
import testnet_backref as backref
import tests.ledger.test_ledger_ingestion as fixtures
from tests.verify.test_verify_checkpoint import ledger

RESET = "2025-06-18"


@unittest.skipUnless(os.environ.get("ARCHIVE_INGESTION_TEST_DSN"),
                     "requires dedicated PostgreSQL integration service")
class IngestionEvidenceTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        self.db = psycopg.connect(os.environ["ARCHIVE_INGESTION_TEST_DSN"],
                                  autocommit=True)
        self.addCleanup(self.db.close)
        schema = sql.Identifier("evidence_" + uuid4().hex)
        self.db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.addCleanup(self.db.execute, sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        self.db.execute(sql.SQL("SET search_path TO {}").format(schema))
        ingestion.initialize(self.db)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        first, self.h2 = ledger(2, bytes(32))
        second, self.h3 = ledger(3, self.h2)
        self.pair = fixtures.TransactionTest.batch(self, 2, 3, [first, second])
        artifact, manifest = self.pair
        self.entry = {
            "reset_date": RESET, "key": artifact.name,
            "artifact_sha256": backref.file_digest(artifact),
            "manifest_sha256": backref.file_digest(manifest)}
        self.catalog = Path(self.temp.name) / "pins.json"

    def write_catalog(self, entry):
        self.catalog.write_text(json.dumps({
            "schema": "stellar-testnet-archive-pins-v1", "entries": [entry]}))
        return {"pin_catalog": self.catalog,
                "pin_catalog_sha256": backref.file_digest(self.catalog)}

    def count(self):
        return self.db.execute("SELECT count(*) FROM ingested_ledgers").fetchone()[0]

    def test_both_checks_and_exact_partial_checkpoint_scope(self):
        options = self.write_catalog(self.entry)
        result = ingestion.ingest(self.db, *self.pair, **options,
                                  checkpoint=(RESET, 2, self.h2.hex()))
        evidence = result["independent_verification"]
        self.assertEqual(evidence["independent_digest"]["status"], "pinned-byte-match")
        self.assertEqual(evidence["checkpoint"]["status"], "anchored-headers")
        self.assertEqual(evidence["checkpoint"]["verified_header_count"], 1)
        self.assertEqual(evidence["checkpoint"]["checkpoint_ledger"], 2)
        self.assertEqual(self.count(), 2)
        self.assertEqual(ingestion.ingest(self.db, *self.pair, **options,
                         checkpoint=(RESET, 2, self.h2.hex())), result)

    def test_missing_evidence_and_wrong_reset_are_not_success(self):
        for options in ({}, {**self.write_catalog({
            **self.entry, "reset_date": "2025-08-14"}),
            "checkpoint": ("2025-08-14", 3, self.h3.hex())},
            {"checkpoint": (RESET, 4, self.h3.hex())}):
            with self.subTest(options=options):
                evidence = ingestion.ingest(self.db, *self.pair,
                    **options)["independent_verification"]
                self.assertEqual(evidence["independent_digest"]["status"], "unavailable")
                self.assertEqual(evidence["checkpoint"]["status"], "unavailable")

    def test_mismatches_abort_before_publication(self):
        cases = [
            (self.write_catalog({**self.entry, "manifest_sha256": "00" * 32}), "manifest"),
            ({"checkpoint": (RESET, 3, "00" * 32)}, "checkpoint hash mismatch"),
            ({"pin_catalog": self.catalog, "pin_catalog_sha256": "00" * 32}, "catalog"),
            ({"pin_catalog": self.catalog}, "both"),
        ]
        for options, error in cases:
            with self.subTest(error=error):
                with self.assertRaisesRegex(ValueError, error):
                    ingestion.ingest(self.db, *self.pair, **options)
                self.assertEqual(self.count(), 0)
                self.assertEqual(self.db.execute(
                    "SELECT count(*) FROM ingested_batches").fetchone()[0], 0)
        ingestion.ingest(self.db, *self.pair, **self.write_catalog(self.entry),
                         checkpoint=(RESET, 3, self.h3.hex()))
        self.assertEqual(self.count(), 2)
