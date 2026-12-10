"""Live upstream-to-PostgreSQL import using complete, independently pinned exports."""

import io
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from uuid import uuid4

import psycopg
from psycopg import sql
from stellar_sdk import xdr

from tests.live.live_historical_regression import FIXTURES, archive
import ledger_ingestion as ingestion
from archive_statistics import read_archive_statistics
from ledger_headers import extract_ledger_header, read_ledger_header


class HistoricalImportTest(unittest.TestCase):
    def test_complete_pinned_import(self):
        # This suite is explicitly invoked by the live CI job. Missing
        # PostgreSQL configuration is an error, not a successful skip.
        dsn = os.environ["ARCHIVE_INGESTION_TEST_DSN"]
        schema = "live_import_" + uuid4().hex
        identifier = sql.Identifier(schema)
        publish = runpy.run_path(str(Path(ingestion.__file__).with_name(
            "publish-coverage.py")))
        with psycopg.connect(dsn, autocommit=True) as admin:
            admin.execute(sql.SQL("CREATE SCHEMA {}").format(identifier))
            try:
                with tempfile.TemporaryDirectory() as root, psycopg.connect(
                        dsn, options="-c search_path=" + schema) as writer, psycopg.connect(
                        dsn, options="-c search_path=" + schema) as reader:
                    ingestion.initialize(writer)
                    batches, ledgers, statistics, coverage, retained = [], [], [], [], []
                    self.assertEqual(publish["build_committed_coverage"](reader)["resets"], [])
                    for reset, relative, seq, size, decoded_size, digest in FIXTURES:
                        collected = archive.collect(
                            reset, relative, root, size, expected_size=size,
                            max_decoded_bytes=decoded_size, expected_sha256=digest)
                        artifact = Path(collected["artifact"])
                        manifest = Path(collected["manifest"])
                        self.assertEqual(collected["artifact_sha256"], digest)
                        self.assertEqual(artifact.stat().st_size, size)
                        decoded = io.BytesIO()
                        self.assertEqual(archive.validate_payload(
                            artifact, seq, seq, decoded_size, decoded_sink=decoded), decoded_size)
                        # The pinned fixtures each contain one complete ledger.
                        payload = decoded.getvalue()[12:]
                        meta = xdr.LedgerCloseMeta.from_xdr_bytes(payload)
                        self.assertEqual(meta.to_xdr_bytes(), payload)
                        header = extract_ledger_header(meta)
                        self.assertEqual(header.ledger_sequence, seq)
                        counts = ingestion.ledger_counts(meta)
                        key = archive.PREFIX + reset + "/" + relative
                        result = ingestion.ingest(
                            writer, artifact, manifest, max_compressed_bytes=size,
                            max_decoded_bytes=decoded_size)
                        self.assertEqual((result["reset_date"], result["source_key"],
                                          result["ledger_count"]), (reset, key, 1))
                        batches.append((reset, key, seq, seq, digest, size))
                        ledgers.append((reset, seq, payload, header.ledger_version, *counts))
                        statistics.append(dict(zip(
                            ("reset_date", "batch_count", "compressed_bytes", "ledger_count",
                             "close_meta_bytes", "transaction_count", "operation_count",
                             "contract_event_count"),
                            (reset, 1, size, 1, len(payload), *counts))))
                        coverage.append({"reset_date": reset, "ranges": [[seq, seq]]})
                        retained.append((artifact, manifest, size, decoded_size, reset, seq, header))

                    def verify_committed():
                        # Use a separate connection to prove durable publication.
                        with reader.transaction():
                            self.assertEqual(reader.execute(
                                "SELECT reset_date::text, source_key, first_ledger, last_ledger, "
                                "artifact_sha256, artifact_size FROM ingested_batches "
                                "ORDER BY reset_date, source_key").fetchall(), batches)
                            self.assertEqual(reader.execute(
                                "SELECT reset_date::text, sequence, close_meta, protocol_version, "
                                "transaction_count, operation_count, contract_event_count "
                                "FROM ingested_ledgers ORDER BY reset_date, sequence"
                            ).fetchall(), ledgers)
                            self.assertEqual(read_archive_statistics(reader), statistics)
                            for _, _, _, _, reset, seq, header in retained:
                                self.assertEqual(read_ledger_header(reader, reset, seq), header)
                        self.assertEqual(publish["build_committed_coverage"](reader)["resets"],
                                         coverage)
                        self.assertEqual(publish["build_coverage"](root)["resets"], coverage)
                        self.assertEqual(ingestion.archive_summary(reader)["totals"], {
                            "ledgers": len(ledgers),
                            "transactions": sum(row[4] for row in ledgers),
                            "operations": sum(row[5] for row in ledgers),
                            "contract_events": sum(row[6] for row in ledgers),
                        })

                    verify_committed()
                    # Reimport every original object; coverage and counts must
                    # remain identical without replacing retained upstream bytes.
                    for artifact, manifest, size, decoded_size, *_ in retained:
                        ingestion.ingest(writer, artifact, manifest,
                                         max_compressed_bytes=size, max_decoded_bytes=decoded_size)
                    verify_committed()
            finally:
                admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(identifier))


if __name__ == "__main__":
    unittest.main()
