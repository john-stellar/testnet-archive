"""Test migration ordering offline and transactional behavior on PostgreSQL."""

import os
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from database_migrations import load_migrations, migrate, MIGRATION_DIRECTORY


class MigrationFilesTest(unittest.TestCase):
    def test_repository_migrations(self):
        rows = load_migrations()
        self.assertEqual(rows[0].version, 1)
        self.assertIn("archive_storage_objects", rows[0].sql)
        self.assertEqual(len(rows[0].checksum), 64)
        operations = next(row for row in rows if row.name.endswith("-archive-operations.sql"))
        self.assertIn("CREATE TABLE archive_operations", operations.sql)
        self.assertIn("CREATE TABLE archive_operation_results", operations.sql)

    def test_invalid_sequence_and_names(self):
        for filenames in ([], ["0002-gap.sql"], ["bad.sql"],
                          ["0001-first.sql", "0001-other.sql"]):
            with self.subTest(filenames=filenames), tempfile.TemporaryDirectory() as temp:
                for filename in filenames:
                    (Path(temp) / filename).write_text("SELECT 1;")
                with self.assertRaises(ValueError):
                    load_migrations(temp)


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_MIGRATION_DSN"),
                     "PostgreSQL migration service not configured")
class PostgresMigrationFixture(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        self.connection = psycopg.connect(
            os.environ["ARCHIVE_TEST_MIGRATION_DSN"], autocommit=True)
        self.addCleanup(self.connection.close)
        self.schema = sql.Identifier("migration_" + uuid4().hex)
        self.connection.execute(sql.SQL("CREATE SCHEMA {}").format(self.schema))
        self.addCleanup(self.connection.execute,
                        sql.SQL("DROP SCHEMA {} CASCADE").format(self.schema))
        self.connection.execute(sql.SQL("SET search_path TO {}").format(self.schema))
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        first = load_migrations()[0]
        (self.directory / first.name).write_bytes((MIGRATION_DIRECTORY / first.name).read_bytes())


class PostgresMigrationTest(PostgresMigrationFixture):
    def test_fresh_install_and_idempotence(self):
        self.assertEqual(migrate(self.connection, self.directory), [1])
        self.assertEqual(migrate(self.connection, self.directory), [])
        self.assertEqual(self.connection.execute(
            "SELECT version FROM archive_schema_migrations").fetchall(), [(1,)])
        self.connection.execute(
            "INSERT INTO archive_storage_objects "
            "(endpoint, bucket, object_key, archive_key, size_bytes) "
            "VALUES ('https://example.test', 'bucket', 'key', 'key', 7)")
        (self.directory / "0002-add-note.sql").write_text(
            "ALTER TABLE archive_storage_objects ADD COLUMN note TEXT;")
        self.assertEqual(migrate(self.connection, self.directory), [2])
        self.assertEqual(self.connection.execute(
            "SELECT size_bytes, note FROM archive_storage_objects").fetchone(), (7, None))

    def test_legacy_baseline_preserves_data(self):
        self.connection.execute(load_migrations(self.directory)[0].sql, prepare=False)
        self.connection.execute(
            "INSERT INTO archive_storage_objects "
            "(endpoint, bucket, object_key, archive_key, size_bytes) "
            "VALUES ('https://example.test', 'bucket', 'key', 'key', 4)")
        self.assertEqual(migrate(self.connection, self.directory), [1])
        self.assertEqual(self.connection.execute(
            "SELECT size_bytes FROM archive_storage_objects").fetchone(), (4,))

    def test_checksum_and_unknown_history_rejected(self):
        migrate(self.connection, self.directory)
        path = next(self.directory.glob("0001-*.sql"))
        original = path.read_bytes()
        path.write_bytes(original + b"\n-- edited\n")
        with self.assertRaisesRegex(ValueError, "history differs"):
            migrate(self.connection, self.directory)
        path.write_bytes(original)
        self.connection.execute(
            "INSERT INTO archive_schema_migrations (version, name, checksum) "
            "VALUES (2, '0002-unknown.sql', repeat('0', 64))")
        with self.assertRaisesRegex(ValueError, "history differs"):
            migrate(self.connection, self.directory)

    def test_failed_upgrade_rolls_back_all_pending_changes(self):
        import psycopg
        migrate(self.connection, self.directory)
        (self.directory / "0002-add-note.sql").write_text(
            "ALTER TABLE archive_storage_objects ADD COLUMN note TEXT;")
        (self.directory / "0003-broken.sql").write_text(
            "SELECT * FROM missing_table;")
        with self.assertRaises(psycopg.Error):
            migrate(self.connection, self.directory)
        self.assertEqual(self.connection.execute(
            "SELECT version FROM archive_schema_migrations").fetchall(), [(1,)])
        self.assertEqual(self.connection.execute(
            "SELECT count(*) FROM information_schema.columns "
            "WHERE table_schema = current_schema() "
            "AND table_name = 'archive_storage_objects' AND column_name = 'note'"
        ).fetchone(), (0,))
        (self.directory / "0003-broken.sql").write_text("SELECT 1;")
        self.assertEqual(migrate(self.connection, self.directory), [2, 3])

    def test_repository_inventory_upgrade_and_observations(self):
        self.assertEqual(migrate(self.connection, self.directory), [1])
        for path in MIGRATION_DIRECTORY.glob("*.sql"):
            (self.directory / path.name).write_bytes(path.read_bytes())
        versions = [row.version for row in load_migrations(self.directory)]
        self.assertIn(2, versions)
        self.assertEqual(migrate(self.connection, self.directory), versions[1:])
        self.assertEqual(migrate(self.connection, self.directory), [])

        execute = self.connection.execute

        def scan(source, day):
            return execute(
                "INSERT INTO source_scans(source, observed_at) VALUES (%s, %s) RETURNING id",
                (source, day + "T00:00:00Z")).fetchone()[0]

        def reset(source, date, seen, populated):
            execute(
                "INSERT INTO discovered_resets VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (source, date, seen, seen, int(populated), 12 if populated else 0,
                 4294967295 if populated else None, 4294967295 if populated else None))

        def artifact(source, date, seen, **overrides):
            values = dict(source=source, reset_date=date,
                          object_key="ledgers/" + date + "/00000000--4294967295.xdr.zst",
                          relative_key="00000000--4294967295.xdr.zst",
                          first_ledger=4294967295, last_ledger=4294967295,
                          size_bytes=12, compression="zstd",
                          first_seen_scan=seen, last_seen_scan=seen)
            values.update(overrides)
            execute("INSERT INTO source_objects VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    tuple(values.values()))

        a = scan("source-a", "2025-01-01")
        b = scan("source-b", "2025-01-02")
        reset("source-a", "2024-01-01", a, True)
        reset("source-a", "2024-02-01", a, False)
        reset("source-b", "2024-01-01", b, True)
        artifact("source-a", "2024-01-01", a)
        artifact("source-b", "2024-01-01", b)

        import psycopg
        for args, overrides in [
            (("source-a", "2024-01-01", a), {}),
            (("source-a", "2024-03-01", a), {}),
            (("source-a", "2024-02-01", a), {"last_seen_scan": b}),
            (("source-a", "2024-02-01", a), {"size_bytes": 0}),
            (("source-a", "2024-02-01", a), {"last_ledger": 4294967296}),
            (("source-a", "2024-02-01", a), {"object_key": "wrong/reset/key"}),
            (("source-a", "2024-02-01", a), {"compression": "gzip"}),
        ]:
            with self.subTest(args=args, overrides=overrides):
                with self.assertRaises(psycopg.IntegrityError):
                    artifact(*args, **overrides)

        latest = scan("source-a", "2025-01-03")
        execute("UPDATE discovered_resets SET last_seen_scan = %s "
                "WHERE source = 'source-a' AND reset_date = '2024-02-01'", (latest,))
        self.assertEqual(execute(
            "SELECT source, listed_in_latest_scan FROM source_object_status ORDER BY source"
        ).fetchall(), [("source-a", False), ("source-b", True)])
        self.assertEqual(execute(
            "SELECT upstream_visible, batch_count FROM source_reset_status "
            "WHERE source = 'source-a' ORDER BY reset_date"
        ).fetchall(), [(False, 1), (True, 0)])
        self.assertEqual(execute(
            "SELECT first_seen_at < last_checked_at FROM source_reset_status "
            "WHERE source = 'source-a' ORDER BY reset_date"
        ).fetchall(), [(True,), (True,)])

    def test_archival_objects_and_provenance_upgrade(self):
        import psycopg

        # Existing physical storage records must survive the forward migration.
        self.assertEqual(migrate(self.connection, self.directory), [1])
        self.connection.execute(
            "INSERT INTO archive_storage_objects "
            "(endpoint, bucket, object_key, archive_key, size_bytes) "
            "VALUES ('https://example.test', 'bucket', 'prefix/key', 'legacy/key', 7)")
        versions = [item.version for item in load_migrations()]
        self.assertEqual(migrate(self.connection), versions[1:])
        self.assertEqual(migrate(self.connection), [])
        self.assertEqual(self.connection.execute(
            "SELECT archive_key, size_bytes FROM archive_storage_objects"
        ).fetchall(), [("legacy/key", 7)])

        relative = "FFFFFFFF--0-15/FFFFFFFD--2-3.xdr.zst"
        digest, network = "a" * 64, "b" * 64
        first, second = "2026-08-14/" + relative, "2026-11-13/" + relative
        insert_object = (
            "INSERT INTO archival_objects "
            "(archive_key, reset_date, relative_key, first_ledger, last_ledger, "
            "artifact_sha256, size_bytes, network_id, compression) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
        )
        for key in (first, second):
            self.connection.execute(insert_object,
                (key, key[:10], relative, 2, 3, digest, 7, network, "zstd"))

        insert_provenance = (
            "INSERT INTO archive_object_provenance "
            "(manifest_sha256, archive_key, artifact_sha256, source_uri, "
            "captured_at, manifest_schema, verification_scope) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)"
        )
        def capture(manifest, key=first, artifact=digest):
            self.connection.execute(insert_provenance, (
                manifest, key, artifact,
                "s3://aws-public-blockchain/v1.1/stellar/ledgers/testnet/" + key,
                "2026-12-01T00:00:00Z", "stellar-testnet-backref-v1",
                "local byte integrity only; NOT consensus authenticity"))

        capture("c" * 64)
        capture("d" * 64)
        capture("e" * 64, second)
        self.assertEqual(self.connection.execute(
            "SELECT archive_key, count(*) FROM archive_object_provenance "
            "GROUP BY archive_key ORDER BY archive_key"
        ).fetchall(), [(first, 2), (second, 1)])
        with self.assertRaises(psycopg.errors.UniqueViolation):
            capture("c" * 64, second)
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            capture("f" * 64, first, "0" * 64)
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            capture("f" * 64, "missing/" + relative)
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            self.connection.execute("DELETE FROM archival_objects WHERE archive_key = %s", (first,))
        with self.assertRaises(psycopg.errors.UniqueViolation):
            self.connection.execute(insert_object,
                (first, first[:10], relative, 2, 3, "0" * 64, 7, network, "zstd"))
        for bad in (
            (first, "2026-09-01", relative, 2, 3, digest, 7, network, "zstd"),
            ("2026-09-01/" + relative, "2026-09-01", relative, 3, 2, digest, 7, network, "zstd"),
            ("2026-09-01/" + relative, "2026-09-01", relative, 2, 3, "bad", 7, network, "zstd"),
            ("2026-09-01/" + relative, "2026-09-01", relative, 2, 3, digest, 0, network, "zstd"),
        ):
            with self.subTest(bad=bad), self.assertRaises(psycopg.errors.CheckViolation):
                self.connection.execute(insert_object, bad)
        self.assertEqual(self.connection.execute(
            "SELECT count(*) FROM archival_objects").fetchone(), (2,))
        self.assertEqual(self.connection.execute(
            "SELECT count(*) FROM archive_object_provenance").fetchone(), (3,))

    def install_operation_schema(self):
        self.assertEqual(migrate(self.connection, self.directory), [1])
        for path in MIGRATION_DIRECTORY.glob("*.sql"):
            (self.directory / path.name).write_bytes(path.read_bytes())
        versions = [row.version for row in load_migrations(self.directory)]
        self.assertEqual(migrate(self.connection, self.directory), versions[1:])
        self.assertEqual(migrate(self.connection, self.directory), [])

    def insert_operation(self, *, reset="2026-08-14", sequence=2, transaction=0,
                         operation=0, digest=b"h" * 32, kind=1, payload=b"\x00" * 4):
        self.connection.execute(
            "INSERT INTO archive_operations "
            "(reset_date, ledger_sequence, transaction_index, operation_index, "
            "transaction_hash, operation_type, operation_xdr) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (reset, sequence, transaction, operation, digest, kind, payload))

    def insert_result(self, *, reset="2026-08-14", sequence=2, transaction=0,
                      operation=0, code=-1, payload=b"\x00" * 4):
        self.connection.execute(
            "INSERT INTO archive_operation_results "
            "(reset_date, ledger_sequence, transaction_index, operation_index, "
            "result_code, result_xdr) VALUES (%s, %s, %s, %s, %s, %s)",
            (reset, sequence, transaction, operation, code, payload))

    def test_operation_identity_and_optional_results(self):
        import psycopg
        self.install_operation_schema()
        self.insert_operation()
        self.insert_operation(operation=1)
        self.insert_operation(transaction=1)
        self.insert_operation(sequence=4294967295)
        self.insert_operation(reset="2026-10-01")
        self.insert_result()
        self.insert_result(operation=1, code=0)
        self.insert_result(reset="2026-10-01")
        with self.assertRaises(psycopg.errors.UniqueViolation):
            self.insert_operation()
        with self.assertRaises(psycopg.errors.UniqueViolation):
            self.insert_result()
        for kwargs in ({"sequence": 3}, {"transaction": 2}, {"operation": 2},
                       {"reset": "2026-12-01"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(psycopg.errors.ForeignKeyViolation):
                self.insert_result(**kwargs)
        rows = self.connection.execute(
            "SELECT o.ledger_sequence, o.transaction_index, o.operation_index, r.result_code "
            "FROM archive_operations o LEFT JOIN archive_operation_results r "
            "USING (reset_date, ledger_sequence, transaction_index, operation_index) "
            "WHERE o.reset_date = '2026-08-14' AND o.transaction_hash = %s "
            "ORDER BY o.ledger_sequence, o.transaction_index, o.operation_index",
            (b"h" * 32,)).fetchall()
        self.assertEqual(rows, [(2, 0, 0, -1), (2, 0, 1, 0), (2, 1, 0, None),
                                (4294967295, 0, 0, None)])
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            self.connection.execute(
                "DELETE FROM archive_operations WHERE reset_date = '2026-08-14' "
                "AND ledger_sequence = 2 AND transaction_index = 0 AND operation_index = 0")

    def test_operation_constraints_and_atomic_rollback(self):
        import psycopg
        self.install_operation_schema()
        for kwargs in ({"sequence": 1}, {"sequence": 4294967296}, {"transaction": -1},
                       {"operation": -1}, {"digest": b"x" * 31}, {"kind": -1},
                       {"payload": b""}, {"payload": b"abc"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(psycopg.errors.CheckViolation):
                self.insert_operation(**kwargs)
        with self.assertRaises(psycopg.errors.CheckViolation):
            with self.connection.transaction():
                self.insert_operation()
                self.insert_result(payload=b"")
        self.assertEqual(self.connection.execute(
            "SELECT count(*) FROM archive_operations").fetchone(), (0,))
        self.assertEqual(self.connection.execute(
            "SELECT count(*) FROM archive_operation_results").fetchone(), (0,))
        self.insert_operation()
        with self.assertRaises(psycopg.errors.CheckViolation):
            self.insert_result(payload=b"x")


    def test_import_job_and_batch_constraints(self):
        import psycopg

        for path in MIGRATION_DIRECTORY.glob("*.sql"):
            (self.directory / path.name).write_bytes(path.read_bytes())
        migrate(self.connection, self.directory)
        db = self.connection
        scan = db.execute(
            "INSERT INTO source_scans (source, observed_at) "
            "VALUES ('source-a', CURRENT_TIMESTAMP) RETURNING id").fetchone()[0]
        job = db.execute(
            "INSERT INTO import_jobs (scan_id, total_objects) VALUES (%s, 2) "
            "RETURNING id, state, next_object", (scan,)).fetchone()
        self.assertEqual(job[1:], ("queued", 0))
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            db.execute("INSERT INTO import_jobs (scan_id, total_objects) VALUES (0, 1)")
        insert = (
            "INSERT INTO import_batches "
            "(job_id, total_objects, batch_index, reset_date, object_key, "
            "first_ledger, last_ledger, size_bytes) "
            "VALUES (%s, %s, %s, '2026-01-01', %s, %s, %s, %s)")
        db.execute(insert, (job[0], 2, 0, "batch-a", 2, 10, 100))
        db.execute(insert, (job[0], 2, 1, "batch-b", 11, 20, 200))
        with self.assertRaises(psycopg.errors.UniqueViolation):
            db.execute(insert, (job[0], 2, 0, "batch-c", 21, 30, 100))
        with self.assertRaises(psycopg.errors.UniqueViolation):
            db.execute(insert, (job[0], 2, 1, "batch-a", 2, 10, 100))
        with self.assertRaises(psycopg.errors.CheckViolation):
            db.execute(insert, (job[0], 2, 2, "batch-c", 21, 30, 100))
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            db.execute(insert, (job[0], 3, 2, "batch-c", 21, 30, 100))
        other = db.execute(
            "INSERT INTO import_jobs (scan_id, total_objects) VALUES (%s, 1) "
            "RETURNING id", (scan,)).fetchone()[0]
        with self.assertRaises(psycopg.errors.CheckViolation):
            db.execute(insert, (other, 1, 0, "bad", 10, 2, 100))
        with self.assertRaises(psycopg.errors.CheckViolation):
            db.execute(insert, (other, 1, 0, "bad", 2, 10, 0))
        db.execute(insert, (other, 1, 0, "batch-a", 2, 10, 100))
        with self.assertRaises(psycopg.errors.CheckViolation):
            db.execute("UPDATE import_jobs SET state = 'completed' WHERE id = %s",
                       (job[0],))
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            db.execute("DELETE FROM import_jobs WHERE id = %s", (job[0],))
        with db.transaction():
            db.execute("UPDATE import_batches SET state = 'completed', attempts = 1 "
                       "WHERE job_id = %s AND batch_index = 0", (job[0],))
            db.execute("UPDATE import_jobs SET state = 'running', next_object = 1 "
                       "WHERE id = %s", (job[0],))
        self.assertEqual(db.execute(
            "SELECT batch_index, state FROM import_batches WHERE job_id = %s "
            "ORDER BY batch_index", (job[0],)).fetchall(),
            [(0, "completed"), (1, "queued")])
        self.assertEqual(migrate(db, self.directory), [])


class LedgerHeaderMigrationTest(PostgresMigrationFixture):
    """Exercise the real migration set independently of synthetic upgrade tests."""

    def setUp(self):
        super().setUp()
        for path in MIGRATION_DIRECTORY.glob("*.sql"):
            (self.directory / path.name).write_bytes(path.read_bytes())
        migrate(self.connection, self.directory)

    def insert_header(self, reset="2025-06-18", sequence=2, raw=b"header",
                      previous=b"p" * 32, close_time=0, version=23, digest=None):
        import hashlib
        if digest is None:
            digest = hashlib.sha256(raw).digest()
        self.connection.execute(
            "INSERT INTO archive_ledger_headers "
            "(reset_date, ledger_sequence, ledger_hash, previous_ledger_hash, "
            "close_time, ledger_version, header_xdr) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (reset, sequence, digest, previous, close_time, version, raw))

    def test_header_identity_and_unsigned_boundaries(self):
        self.insert_header()
        self.insert_header(reset="2025-08-14")
        self.insert_header(sequence=4294967295, raw=b"last",
                           close_time=18446744073709551615, version=4294967295)
        self.assertEqual(self.connection.execute(
            "SELECT count(*) FROM archive_ledger_headers").fetchone(), (3,))
        self.assertEqual(self.connection.execute(
            "SELECT close_time FROM archive_ledger_headers WHERE ledger_sequence = 4294967295"
        ).fetchone()[0], 18446744073709551615)
        self.assertEqual(migrate(self.connection, self.directory), [])

    def test_header_constraints(self):
        import psycopg
        self.insert_header()
        for values in ({"raw": b"conflicting"}, {"sequence": 3}):
            with self.subTest(values=values), self.assertRaises(psycopg.errors.UniqueViolation):
                self.insert_header(**values)
        for values in ({"sequence": 0}, {"sequence": 4294967296},
                       {"previous": b"short"}, {"digest": b"x" * 32},
                       {"raw": b""}, {"close_time": -1},
                       {"close_time": 18446744073709551616}, {"version": -1},
                       {"version": 4294967296}):
            with self.subTest(values=values), self.assertRaises(psycopg.errors.CheckViolation):
                self.insert_header(**({"sequence": 4, "raw": b"other"} | values))
        self.assertEqual(self.connection.execute(
            "SELECT count(*) FROM archive_ledger_headers").fetchone(), (1,))

    def test_administrator_audit_schema(self):
        import psycopg

        # LedgerHeaderMigrationTest.setUp already installed the repository migrations.
        self.assertEqual(migrate(self.connection), [])
        execute = self.connection.execute
        request = uuid4()
        denied_request = uuid4()

        def record(event, principal=None, status=None, reason=None,
                   method="POST", route="/admin/imports", request_id=request):
            return execute(
                "INSERT INTO administrator_audit "
                "(request_id, principal, method, route, event, status, reason) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id, observed_at_utc",
                (request_id, principal, method, route, event, status, reason)
            ).fetchone()

        first = record("authenticated", "administrator")
        second = record("response", "administrator", 202)
        third = record("error", "administrator", reason="handler_failed")
        for status, reason in ((403, "https_required"),
                               (400, "query_not_supported"),
                               (401, "authentication_failed")):
            record("denied", status=status, reason=reason, request_id=denied_request)
        self.assertLess(first[0], second[0])
        self.assertLess(second[0], third[0])
        self.assertIsNotNone(first[1].utcoffset())
        self.assertEqual(execute(
            "SELECT event, status FROM administrator_audit "
            "WHERE request_id=%s ORDER BY id", (request,)).fetchall(),
            [("authenticated", None), ("response", 202), ("error", None)])
        for args, kwargs in (
            (("denied",), {"status": 401}),
            (("denied",), {"status": 403, "reason": "authentication_failed"}),
            (("denied", "administrator"), {"status": 401, "reason": "authentication_failed"}),
            (("authenticated",), {}),
            (("authenticated", "administrator"), {"status": 200}),
            (("response", "administrator"), {}),
            (("response", "administrator", 600), {}),
            (("error", "administrator"), {}),
            (("error", "administrator"), {"reason": "raw exception"}),
            (("authenticated", "untrusted identity"), {}),
            (("authenticated", "administrator"), {"method": "raw method"}),
            (("authenticated", "administrator"), {"route": "/admin/imports/raw-id"}),
            (("unknown", "administrator"), {}),
        ):
            with self.subTest(args=args, kwargs=kwargs):
                with self.assertRaises(psycopg.errors.CheckViolation):
                    record(*args, **kwargs)
        with self.assertRaises(psycopg.errors.CheckViolation):
            execute("UPDATE administrator_audit SET observed_at_utc='infinity'")
        self.assertEqual(execute("SELECT count(*) FROM administrator_audit").fetchone(), (6,))
