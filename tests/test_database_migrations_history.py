"""Regression tests for upgrading populated PostgreSQL archive schemas."""

from datetime import date
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from database_migrations import MIGRATION_DIRECTORY, load_migrations, migrate

RESETS = (date(2025, 6, 18), date(2025, 8, 14))
RELATIVE = "FFFFFFFD--2-3.xdr.zst"
HASH = bytes(range(32))
PAYLOAD = bytes.fromhex("00000000ff010200")
ASSETS = ("native", "credit:USD:" + HASH.hex(), "pool:" + HASH.hex())


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_MIGRATION_DSN"),
                     "PostgreSQL migration service not configured")
class ImportedHistoryMigrationTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql

        self.db = psycopg.connect(os.environ["ARCHIVE_TEST_MIGRATION_DSN"],
                                  autocommit=True)
        self.addCleanup(self.db.close)
        schema = sql.Identifier("history_upgrade_" + uuid4().hex)
        self.db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.addCleanup(self.db.execute, sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        self.db.execute(sql.SQL("SET search_path TO {}").format(schema))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.migrations = load_migrations()

    def install_prefix(self, version):
        for migration in self.migrations[:version]:
            (self.directory / migration.name).write_bytes(
                (MIGRATION_DIRECTORY / migration.name).read_bytes())
        return migrate(self.db, self.directory)

    def seed_history(self):
        """SQL-level fixtures of already imported history, not claimed valid XDR."""
        db = self.db
        scan = db.execute(
            "INSERT INTO source_scans(source, observed_at) VALUES "
            "('history-fixture', '2025-09-01T00:00:00Z') RETURNING id").fetchone()[0]
        job = db.execute(
            "INSERT INTO import_jobs(scan_id,total_objects,next_object,state) "
            "VALUES (%s,2,2,'completed') RETURNING id", (scan,)).fetchone()[0]
        for index, reset in enumerate(RESETS):
            key = f"{reset}/{RELATIVE}"
            source = "ledgers/" + key
            digest = hashlib.sha256(PAYLOAD + bytes([index])).hexdigest()
            db.execute("INSERT INTO discovered_resets VALUES (%s,%s,%s,%s,1,8,2,3)",
                       ("history-fixture", reset, scan, scan))
            db.execute("INSERT INTO source_objects VALUES (%s,%s,%s,%s,2,3,8,'zstd',%s,%s)",
                       ("history-fixture", reset, source, RELATIVE, scan, scan))
            db.execute("""INSERT INTO archive_storage_objects
                (endpoint,bucket,object_key,archive_key,size_bytes,version_id)
                VALUES ('https://example.test','history',%s,%s,8,'v1')""", (source, key))
            db.execute("""INSERT INTO archival_objects
                (archive_key,reset_date,relative_key,first_ledger,last_ledger,
                 artifact_sha256,size_bytes,network_id,compression)
                VALUES (%s,%s,%s,2,3,%s,8,%s,'zstd')""",
                       (key, reset, RELATIVE, digest, "a" * 64))
            db.execute("""INSERT INTO archive_object_provenance
                (manifest_sha256,archive_key,artifact_sha256,source_uri,captured_at,
                 manifest_schema,verification_scope)
                VALUES (%s,%s,%s,%s,'2025-09-01T00:00:00Z',
                 'stellar-testnet-backref-v1',
                 'local byte integrity only; NOT consensus authenticity')""",
                       (hashlib.sha256(key.encode()).hexdigest(), key, digest,
                        "s3://example.test/" + source))
            db.execute("""INSERT INTO import_batches
                (job_id,total_objects,batch_index,reset_date,object_key,
                 first_ledger,last_ledger,size_bytes,state,attempts)
                VALUES (%s,2,%s,%s,%s,2,3,8,'completed',1)""", (job, index, reset, source))
            for sequence in (2, 3):
                identity = (reset, sequence)
                header = PAYLOAD + bytes([index, sequence, 0, 0])
                db.execute("""INSERT INTO archive_ledger_headers
                    (reset_date,ledger_sequence,ledger_hash,previous_ledger_hash,
                     close_time,ledger_version,header_xdr)
                    VALUES (%s,%s,%s,%s,%s,23,%s)""",
                           (*identity, hashlib.sha256(header).digest(), HASH,
                            2**63 + sequence, header))
                db.execute("INSERT INTO transaction_envelopes VALUES (%s,%s,0,%s,%s)",
                           (*identity, HASH, PAYLOAD))
                db.execute("INSERT INTO transaction_results VALUES (%s,%s,0,%s)",
                           (*identity, PAYLOAD[::-1]))
                db.execute("INSERT INTO archive_operations VALUES (%s,%s,0,0,%s,1,%s)",
                           (*identity, HASH, PAYLOAD))
                db.execute("INSERT INTO archive_operation_results VALUES (%s,%s,0,0,-1,%s)",
                           (*identity, PAYLOAD))
                for kind, entities in (("account", (HASH,)), ("asset", ASSETS),
                                       ("contract", (HASH,))):
                    for entity in entities:
                        # Table names come only from the fixed literals above.
                        db.execute(f"INSERT INTO {kind}_ledger_activity VALUES (%s,%s,%s)",
                                   (*identity, entity))
                        db.execute(f"INSERT INTO {kind}_transaction_activity VALUES (%s,%s,0,%s)",
                                   (*identity, entity))
                db.execute("""INSERT INTO diagnostic_events VALUES
                    (%s,%s,0,0,%s,false,1,%s,%s)""",
                           (*identity, HASH, HASH, bytes(4) + PAYLOAD * 3))
                db.execute("""INSERT INTO ledger_entry_change_streams VALUES
                    (%s,%s,0,'operation',0,0,NULL)""", identity)
                db.execute("""INSERT INTO ledger_entry_changes
                    (reset_date,ledger_sequence,stream_index,change_index,change_type,
                     ledger_key_xdr,change_xdr) VALUES (%s,%s,0,0,2,%s,%s)""",
                           (*identity, PAYLOAD, bytes.fromhex("00000002") + PAYLOAD))
                for event_index in (0, 1):
                    event_id = db.execute("""INSERT INTO archive_contract_events
                        (reset_date,ledger_sequence,transaction_index,event_stream,
                         event_index,event_type,contract_id,event_xdr)
                        VALUES (%s,%s,0,'transaction',%s,1,%s,%s) RETURNING id""",
                                          (*identity, event_index, HASH, PAYLOAD)).fetchone()[0]
                    db.execute("INSERT INTO archive_contract_event_topics VALUES (%s,0,%s)",
                               (event_id, PAYLOAD * 512))

    def seed_verification(self):
        for key, reset, digest in self.db.execute(
                "SELECT archive_key,reset_date,artifact_sha256 FROM archival_objects").fetchall():
            result = self.db.execute("""INSERT INTO archive_verification_results
                (archive_key,artifact_sha256,reset_date,first_ledger,last_ledger,
                 check_kind,outcome,checked_at,verifier_version)
                VALUES (%s,%s,%s,2,3,'ledger_sequences','passed',
                        '2025-09-02T00:00:00Z','fixture-v1') RETURNING id""",
                                     (key, digest, reset)).fetchone()[0]
            self.db.execute("""INSERT INTO archive_coverage_ranges
                (verification_id,reset_date,first_ledger,last_ledger)
                VALUES (%s,%s,2,3)""", (result, reset))

    def snapshot(self):
        """Capture old columns and exact row values, including bytes and timestamps."""
        columns = self.db.execute("""SELECT table_name,column_name
            FROM information_schema.columns
            WHERE table_schema=current_schema()
            ORDER BY table_name,ordinal_position""").fetchall()
        names = {}
        for table, column in columns:
            names.setdefault(table, []).append(column)
        return {table: (cols, self.rows(table, cols)) for table, cols in names.items()}

    def rows(self, table, columns):
        from psycopg import sql
        # JSONB rendered as text avoids converting large numeric values to floats.
        return self.db.execute(sql.SQL(
            "SELECT to_jsonb(r)::text FROM (SELECT {} FROM {}) r ORDER BY 1"
        ).format(sql.SQL(",").join(map(sql.Identifier, columns)),
                 sql.Identifier(table))).fetchall()

    def assert_preserved(self, before):
        for table, (columns, expected) in before.items():
            with self.subTest(table=table):
                actual = self.rows(table, columns)
                if table == "archive_schema_migrations":
                    # New migrations append rows; the old checksums and times stay exact.
                    self.assertTrue(set(expected).issubset(actual))
                else:
                    self.assertEqual(actual, expected)

    def test_populated_history_upgrade_and_retry(self):
        self.assertEqual(self.install_prefix(13), list(range(1, 14)))
        self.seed_history()
        before = self.snapshot()
        for table in ("archive_ledger_headers", "transaction_envelopes",
                      "archive_contract_events", "ledger_entry_changes", "import_batches"):
            self.assertTrue(before[table][1], table)
        self.assertEqual(self.install_prefix(15), [14, 15])
        self.assert_preserved(before)
        self.seed_verification()
        self.assertEqual(self.db.execute(
            "SELECT count(*) FROM archive_current_coverage").fetchone(), (2,))
        self.db.execute("""INSERT INTO administrator_audit
            (request_id,principal,method,route,event,status)
            VALUES (%s,'administrator','GET','/admin/imports','response',200)""", (uuid4(),))
        before = self.snapshot()
        self.assertEqual(self.install_prefix(16), [16])
        self.assert_preserved(before)
        for reset in RESETS:
            self.db.execute("INSERT INTO asset_ledger_activity VALUES (%s,2,%s)",
                            (reset, "contract:" + HASH.hex()))
            self.db.execute("INSERT INTO asset_transaction_activity VALUES (%s,2,0,%s)",
                            (reset, "contract:" + HASH.hex()))
        before = self.snapshot()
        self.assertEqual(self.install_prefix(17), [17])
        self.assert_preserved(before)
        for reset in RESETS:
            self.db.execute("INSERT INTO muxed_account_ledger_activity VALUES (%s,2,%s,%s)",
                            (reset, HASH, 2**64 - 1))
            self.db.execute("INSERT INTO muxed_account_transaction_activity VALUES (%s,2,0,%s,%s)",
                            (reset, HASH, 2**64 - 1))
        before = self.snapshot()
        self.assertEqual(migrate(self.db), [m.version for m in self.migrations[17:]])
        self.assert_preserved(before)
        final = self.snapshot()
        self.assertEqual(migrate(self.db), [])
        self.assertEqual(self.snapshot(), final)
        self.assertEqual(self.db.execute(
            "SELECT version,name,checksum FROM archive_schema_migrations ORDER BY version"
        ).fetchall(), [(m.version, m.name, m.checksum) for m in self.migrations])

    def test_failed_pending_batch_preserves_history(self):
        import psycopg
        self.install_prefix(13)
        self.seed_history()
        before = self.snapshot()
        for migration in self.migrations[13:]:
            (self.directory / migration.name).write_bytes(
                (MIGRATION_DIRECTORY / migration.name).read_bytes())
        broken = self.directory / f"{len(self.migrations) + 1:04d}-injected-failure.sql"
        broken.write_text("DELETE FROM transaction_results; SELECT 1 / 0;")
        with self.assertRaises(psycopg.errors.DivisionByZero):
            migrate(self.db, self.directory)
        self.assertEqual(self.snapshot(), before)
        broken.unlink()
        self.assertEqual(migrate(self.db, self.directory),
                         [m.version for m in self.migrations[13:]])
        self.assert_preserved(before)
