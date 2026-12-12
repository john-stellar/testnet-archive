"""Live upstream-to-PostgreSQL import using complete, independently pinned exports."""

from tools import tool_path
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from uuid import uuid4
from urllib.parse import urlencode

import psycopg
from psycopg import sql
from stellar_sdk import xdr

from tests.live.historical_regression import FIXTURES, archive
from tests.admin.test_auth import DIGEST, TOKEN, admin_auth, request
from import_jobs import JOBS_ENV, JOBS_ROUTE
from import_object_resolution import BYTE_LIMIT_ENV, OBJECT_LIMIT_ENV, RECORD_LIMIT_ENV, RESOLVE_ROUTE, SOURCE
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
        publish = runpy.run_path(str(tool_path("publish/coverage.py")))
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


    def test_dashboard_selected_historical_range(self):
        # A bounded inventory of previously observed, independently pinned
        # public objects, not a claim about a complete live discovery scan.
        # Select just one reset and one ledger through the real dashboard API.
        reset, relative, seq, size, decoded_size, digest = FIXTURES[1]
        key = archive.PREFIX + reset + "/" + relative
        ranges = [{"reset_date": reset, "first_ledger": seq, "last_ledger": seq}]
        dsn = os.environ["ARCHIVE_INGESTION_TEST_DSN"]
        publish = runpy.run_path(str(tool_path("publish/coverage.py")))
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inventory, jobs = root / "inventory.sqlite", root / "jobs.sqlite"
            retained = root / "archive"
            with sqlite3.connect(inventory) as db:
                db.executescript("""
                    CREATE TABLE source_scans (id INTEGER PRIMARY KEY, source TEXT, observed_at TEXT);
                    CREATE TABLE source_objects (source TEXT, reset_date TEXT, object_key TEXT,
                        relative_key TEXT, first_ledger INTEGER, last_ledger INTEGER, size_bytes INTEGER,
                        compression TEXT, last_seen_scan INTEGER);
                """)
                db.execute("INSERT INTO source_scans VALUES (?, ?, ?)",
                           (1, SOURCE, "2026-12-05T00:00:00Z"))
                db.executemany("INSERT INTO source_objects VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", [
                    (SOURCE, date, archive.PREFIX + date + "/" + name,
                     name, ledger, ledger, length, "zstd", 1)
                    for date, name, ledger, length, _, _ in FIXTURES
                ])
            origin = "https://admin.example.test"
            app = admin_auth.create_app({
                admin_auth.DIGEST_ENV: DIGEST,
                admin_auth.ACCOUNTS_ENV: "administrator",
                admin_auth.AUDIT_ENV: root / "audit.sqlite",
                admin_auth.ORIGIN_ENV: origin,
                JOBS_ENV: jobs,
                "TESTNET_ARCHIVE_SOURCE_INVENTORY_DATABASE": str(inventory),
                OBJECT_LIMIT_ENV: "1",
                BYTE_LIMIT_ENV: str(size),
                RECORD_LIMIT_ENV: "1",
            })

            def call(path, method="GET", query="", payload=None):
                raw = b"" if payload is None else json.dumps(payload).encode()
                return request(app, PATH_INFO=path, REQUEST_METHOD=method,
                               QUERY_STRING=query, HTTP_AUTHORIZATION="Bearer " + TOKEN,
                               HTTP_ORIGIN=origin, HTTP_X_CSRF_PROTECTION="1",
                               HTTP_SEC_FETCH_SITE="same-origin", CONTENT_TYPE="application/json",
                               CONTENT_LENGTH=str(len(raw)), **{"wsgi.input": io.BytesIO(raw)})

            dashboard = call("/admin/imports")
            self.assertEqual(dashboard["status"], "200 OK")
            self.assertIn(reset.encode(), dashboard["body"])
            self.assertIn(b"range-confirmation", dashboard["body"])
            resolved = call(RESOLVE_ROUTE, query=urlencode({"ranges": json.dumps(ranges)}))
            self.assertEqual(resolved["status"], "200 OK")
            plan = json.loads(resolved["body"])
            self.assertEqual(plan["ranges"], ranges)
            self.assertEqual(plan["missing_ranges"], [])
            self.assertEqual(plan["objects"], [{**ranges[0], "object_key": key, "size_bytes": size}])
            self.assertFalse(jobs.exists())
            queued = call(JOBS_ROUTE, "POST", payload={"scan_id": plan["scan_id"], "ranges": ranges})
            self.assertEqual(queued["status"], "201 Created")
            job = json.loads(queued["body"])
            self.assertEqual((job["state"], job["total_objects"], job["next_object"]), ("queued", 1, 0))

            # Exercise the shipped worker CLI, including durable queue claiming,
            # resource limits, real HTTPS collection, and whole-object checkpoint.
            subprocess.run([
                sys.executable, str(tool_path("imports/job-worker.py")),
                "--database", str(jobs), "--archive", str(retained),
                "--max-bytes", str(size), "--max-decoded-bytes", str(decoded_size),
                "--job-network-bytes", str(size * 3), "--job-disk-bytes", str(1024**2),
                "--job-runtime-seconds", "120",
            ], check=True, timeout=150)
            completed = call(JOBS_ROUTE + "/" + str(job["id"]))
            self.assertEqual(completed["status"], "200 OK")
            result = json.loads(completed["body"])
            self.assertEqual((result["state"], result["total_objects"], result["next_object"]),
                             ("completed", 1, 1))
            folder = retained / archive.backup_path(reset, relative)
            artifact = folder / Path(relative).name
            manifest = folder / (artifact.name + ".backref.json")
            self.assertEqual(artifact.stat().st_size, size)
            self.assertEqual(hashlib.sha256(artifact.read_bytes()).hexdigest(), digest)
            self.assertEqual(list(retained.rglob("*.backref.json")), [manifest])
            audit = archive.audit(retained, verify_ledger_sequences=True)
            self.assertEqual(audit["failed"], 0)
            self.assertEqual(len(audit["results"]), 1)
            self.assertEqual(audit["results"][0]["artifact_sha256"], digest)
            decoded = io.BytesIO()
            self.assertEqual(archive.validate_payload(
                artifact, seq, seq, decoded_size, decoded_sink=decoded), decoded_size)
            payload = decoded.getvalue()[12:]

            # Collection completion is not database ingestion. Apply the
            # separate importer and verify committed records independently.
            schema = "dashboard_import_" + uuid4().hex
            identifier = sql.Identifier(schema)
            with psycopg.connect(dsn, autocommit=True) as admin:
                admin.execute(sql.SQL("CREATE SCHEMA {}").format(identifier))
                try:
                    with psycopg.connect(dsn, options="-c search_path=" + schema) as writer, psycopg.connect(
                            dsn, options="-c search_path=" + schema) as reader:
                        ingestion.initialize(writer)
                        self.assertEqual(publish["build_committed_coverage"](reader)["resets"], [])
                        ingestion.ingest(writer, artifact, manifest,
                                         max_compressed_bytes=size, max_decoded_bytes=decoded_size)
                        with reader.transaction():
                            self.assertEqual(reader.execute(
                                "SELECT reset_date::text, source_key, first_ledger, last_ledger, "
                                "artifact_sha256, artifact_size FROM ingested_batches"
                            ).fetchall(), [(reset, key, seq, seq, digest, size)])
                            self.assertEqual(reader.execute(
                                "SELECT reset_date::text, sequence, close_meta FROM ingested_ledgers"
                            ).fetchall(), [(reset, seq, payload)])
                        self.assertEqual(publish["build_committed_coverage"](reader)["resets"],
                                         [{"reset_date": reset, "ranges": [[seq, seq]]}])
                finally:
                    admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(identifier))


if __name__ == "__main__":
    unittest.main()
