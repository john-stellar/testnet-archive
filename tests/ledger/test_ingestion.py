"""Integration tests for the PostgreSQL batch transaction boundary."""

from tools import tool_path
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest

import zstandard

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import ledger_ingestion as ingestion
import testnet_backref as backref
from tests.verify.test_ledger_records import record as unhashed_record


def hashed_metadata(meta):
    from hashlib import sha256
    from stellar_sdk import xdr

    entry = getattr(meta, f"v{meta.v}").ledger_header
    entry.hash = xdr.Hash(sha256(entry.header.to_xdr_bytes()).digest())
    return meta.to_xdr_bytes()


def record(sequence):
    from stellar_sdk import xdr

    return hashed_metadata(xdr.LedgerCloseMeta.from_xdr_bytes(unhashed_record(sequence)))

DSN = os.environ.get("ARCHIVE_INGESTION_TEST_DSN")


@unittest.skipUnless(DSN, "requires dedicated PostgreSQL integration service")
class TransactionTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.db = psycopg.connect(DSN)
        self.addCleanup(self.db.close)
        # CI supplies an isolated, disposable database.
        ingestion.initialize(self.db)
        with self.db.transaction():
            self.db.execute("TRUNCATE ingested_batches, ingested_ledgers, ingested_archive_statistics, ingested_archive_growth")
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def batch(self, first, last, records, reset="2025-06-18", partition=False):
        name = f"{2**32 - 1 - first:08X}--{first}-{last}.xdr.zst"
        relative = "FFFFFFFF--0-63/" + name if partition else name
        folder = Path(self.temp.name) / reset / relative
        folder.mkdir(parents=True, exist_ok=True)
        artifact = folder / name
        manifest = folder / "manifest.json"
        raw = struct.pack(">III", first, last, len(records)) + b"".join(records)
        artifact.write_bytes(zstandard.ZstdCompressor().compress(raw))
        source = "s3://aws-public-blockchain/v1.1/stellar/ledgers/testnet/" + reset + "/" + relative
        manifest.write_text(json.dumps(backref.make_manifest(artifact, reset, source, first, last)))
        return artifact, manifest

    def counts(self):
        # An independent reader sees only committed records.
        import psycopg
        with psycopg.connect(DSN) as reader:
            return tuple(reader.execute("SELECT count(*) FROM " + table).fetchone()[0]
                         for table in ("ingested_batches", "ingested_ledgers"))

    def test_committed_ledgers_become_publicly_searchable_and_browsable(self):
        from contextlib import closing
        from http.client import HTTPConnection
        from http.server import ThreadingHTTPServer
        from threading import Thread
        from uuid import uuid4

        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        from stellar_sdk import xdr
        from database_migrations import migrate
        from tests.source.test_inventory_api import api

        schema = "public_headers_" + uuid4().hex
        self.db.autocommit = True
        self.db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        self.addCleanup(self.db.execute,
                        sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        self.db.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
        migrate(self.db)
        ingestion.initialize(self.db)
        scoped_dsn = make_conninfo(DSN, options="-c search_path=" + schema)

        # A fresh real PostgreSQL connection per search request, using the
        # production handler's pool interface without requiring a pool package.
        class SearchPool:
            def connection(self):
                return psycopg.connect(scoped_dsn)

        server = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            api.handler(Path(self.temp.name) / "catalog.sqlite3",
                        archive_dsn=scoped_dsn, search_pool=SearchPool()))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

        def request(path, expected_status=200):
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as client:
                client.request("GET", path)
                response = client.getresponse()
                body = response.read()
                self.assertEqual(response.status, expected_status, path)
                self.assertIsNone(response.getheader("Set-Cookie"))
                self.assertIsNone(response.getheader("WWW-Authenticate"))
                return body

        old, new = "2025-06-18", "2025-08-14"
        raw = {2: record(2), 3: record(3)}
        expected_hashes = {n: xdr.LedgerCloseMeta.from_xdr_bytes(payload)
                           .v0.ledger_header.hash.hash.hex() for n, payload in raw.items()}
        query = "/api/v1/search/ledgers?q=2"
        self.assertEqual(json.loads(request(query))["matches"], [])
        self.assertIn(b'href="/records/ledgers"', request("/records"))

        ingestion.ingest(self.db, *self.batch(2, 3, [raw[2], raw[3]], old))
        ingestion.ingest(self.db, *self.batch(2, 2, [raw[2]], new))
        self.assertEqual(json.loads(request(query))["matches"], [])

        # A late corrupt retained record aborts the entire publication chunk.
        corrupt = bytearray(raw[3])
        corrupt[4] ^= 1  # Structurally valid XDR, but its embedded hash is wrong.
        self.db.execute("UPDATE ingested_ledgers SET close_meta = %s "
                        "WHERE reset_date = %s AND sequence = 3", (bytes(corrupt), old))
        with self.assertRaises(ValueError):
            ingestion.publish_headers(self.db)
        self.assertEqual(json.loads(request(query))["matches"], [])
        self.db.execute("UPDATE ingested_ledgers SET close_meta = %s "
                        "WHERE reset_date = %s AND sequence = 3", (raw[3], old))

        self.assertEqual(ingestion.publish_headers(self.db, limit=1), {"headers_published": 1})
        self.assertEqual(ingestion.publish_headers(self.db), {"headers_published": 2})
        self.assertEqual(ingestion.publish_headers(self.db), {"headers_published": 0})

        matches = json.loads(request(query))["matches"]
        self.assertEqual(matches, [
            {"reset_date": reset, "ledger_sequence": 2, "hash": expected_hashes[2]}
            for reset in (new, old)])
        for reset, sequences in ((old, (2, 3)), (new, (2,))):
            listing = request("/records/ledgers?reset=" + reset)
            for sequence in sequences:
                with self.subTest(reset=reset, sequence=sequence):
                    path = f"/records/ledgers/{reset}/{sequence}"
                    self.assertIn(f'href="{path}"'.encode(), listing)
                    detail = request(path)
                    self.assertIn(f"Ledger {reset} / {sequence}".encode(), detail)
                    self.assertIn(expected_hashes[sequence].encode(), detail)
                    scoped = json.loads(request(
                        f"/api/v1/search?q={sequence}&reset={reset}"))
                    self.assertEqual(scoped["matches"], [
                        {"reset_date": reset, "ledger_sequence": sequence,
                         "hash": expected_hashes[sequence]}])
        self.assertNotIn(f"/records/ledgers/{new}/3".encode(),
                         request("/records/ledgers?reset=" + new))
        request(f"/records/ledgers/{new}/3", 404)
        self.assertEqual(json.loads(request(f"/api/v1/search?q=3&reset={new}"))["matches"], [])

        # Retrying an original batch leaves published records unchanged.
        ingestion.ingest(self.db, *self.batch(2, 2, [raw[2]], new))
        self.assertEqual(ingestion.publish_headers(self.db), {"headers_published": 0})
        self.assertEqual(json.loads(request(query))["matches"], matches)

    def test_second_reset_preserves_first_published_history(self):
        import runpy
        from contextlib import closing
        from http.client import HTTPConnection
        from http.server import ThreadingHTTPServer
        from threading import Thread
        from uuid import uuid4

        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        from stellar_sdk import xdr
        from database_migrations import migrate
        from tests.source.test_inventory_api import api

        schema = "second_reset_" + uuid4().hex
        self.db.autocommit = True
        self.db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        self.addCleanup(self.db.execute,
                        sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        self.db.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
        migrate(self.db)
        ingestion.initialize(self.db)
        scoped_dsn = make_conninfo(DSN, options="-c search_path=" + schema)
        coverage = runpy.run_path(str(tool_path("publish/coverage.py")))[
            "build_committed_coverage"]

        class SearchPool:
            def connection(self):
                return psycopg.connect(scoped_dsn)

        server = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            api.handler(Path(self.temp.name) / "second-reset.sqlite3",
                        archive_dsn=scoped_dsn, search_pool=SearchPool()))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

        def request(path, expected=200):
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as client:
                client.request("GET", path)
                response = client.getresponse()
                body = response.read()
                self.assertEqual(response.status, expected, path)
                return body

        old, new = "2025-06-18", "2025-08-14"
        first = record(2)
        # Same sequence and exact reset-relative source key, different valid
        # header hash and bytes. Neither identity may replace the other.
        meta = xdr.LedgerCloseMeta.from_xdr_bytes(first)
        meta.v0.ledger_header.header.ledger_version = xdr.Uint32(
            meta.v0.ledger_header.header.ledger_version.uint32 + 1)
        second = hashed_metadata(meta)
        hashes = [xdr.LedgerCloseMeta.from_xdr_bytes(raw).v0.ledger_header.hash.hash.hex()
                  for raw in (first, second)]
        self.assertNotEqual(hashes[0], hashes[1])
        first_batch = self.batch(2, 2, [first], old, partition=True)
        old_only = self.batch(3, 3, [record(3)], old, partition=True)
        second_batch = self.batch(2, 2, [second], new, partition=True)
        self.assertEqual(first_batch[0].name, second_batch[0].name)
        original = {path: path.read_bytes() for pair in (first_batch, old_only) for path in pair}

        def search(reset, sequence=2):
            return json.loads(request(f"/api/v1/search?q={sequence}&reset={reset}"))["matches"]

        def match(reset, digest):
            return {"reset_date": reset, "ledger_sequence": 2, "hash": digest}

        def old_rows():
            return [self.db.execute("SELECT * FROM " + table + " WHERE reset_date = %s",
                                    (old,)).fetchall()
                    for table in ("ingested_batches", "ingested_ledgers")]

        for batch in (first_batch, old_only):
            ingestion.ingest(self.db, *batch)
        self.assertEqual(ingestion.publish_headers(self.db), {"headers_published": 2})
        self.assertEqual(coverage(self.db)["resets"], [
            {"reset_date": old, "ranges": [[2, 3]]}])
        self.assertEqual(search(old), [match(old, hashes[0])])
        self.assertEqual(search(new), [])
        request(f"/records/ledgers/{new}/2", 404)
        baseline = old_rows()
        old_detail = f"/records/ledgers/{old}/2"
        old_before = request(old_detail)
        self.assertIn(hashes[0].encode(), old_before)

        ingestion.ingest(self.db, *second_batch)
        # The raw import must not change existing public results or imply
        # that its normalized header has already been published.
        self.assertEqual(search(old), [match(old, hashes[0])])
        self.assertEqual(search(new), [])
        self.assertEqual(ingestion.publish_headers(self.db), {"headers_published": 1})
        self.assertEqual(coverage(self.db)["resets"], [
            {"reset_date": old, "ranges": [[2, 3]]},
            {"reset_date": new, "ranges": [[2, 2]]}])
        self.assertEqual(search(old), [match(old, hashes[0])])
        self.assertEqual(search(new), [match(new, hashes[1])])
        self.assertEqual(json.loads(request("/api/v1/search/ledgers?q=2"))["matches"],
                         [match(new, hashes[1]), match(old, hashes[0])])
        self.assertIn(hashes[0].encode(), request(old_detail))
        self.assertNotIn(hashes[1].encode(), request(old_detail))
        new_detail = request(f"/records/ledgers/{new}/2")
        self.assertIn(hashes[1].encode(), new_detail)
        self.assertNotIn(hashes[0].encode(), new_detail)
        self.assertTrue(search(old, 3))
        self.assertEqual(search(new, 3), [])
        request(f"/records/ledgers/{new}/3", 404)

        # Retry the second reset and verify original source rows and bytes
        # remain intact, with no duplicate ledger or batch identities.
        ingestion.ingest(self.db, *second_batch)
        self.assertEqual(ingestion.publish_headers(self.db), {"headers_published": 0})
        self.assertEqual([set(rows) for rows in old_rows()],
                         [set(rows) for rows in baseline])
        self.assertEqual(self.db.execute("SELECT count(*) FROM ingested_batches").fetchone()[0], 3)
        self.assertEqual(self.db.execute("SELECT count(*) FROM ingested_ledgers").fetchone()[0], 3)
        self.assertEqual({path: path.read_bytes() for path in original}, original)

    def test_complete_reset_reconstruction_from_original_artifacts(self):
        import importlib.util
        import runpy
        import shutil
        from unittest.mock import patch
        from uuid import uuid4

        from psycopg import sql
        from database_migrations import migrate
        from ledger_order import read_ordered_transactions
        from tests.ledger.test_order import ordered_fixture
        from tests.test_event_order import v3

        tools_dir = Path(__file__).resolve().parents[2] / "tools"

        def load(name):
            spec = importlib.util.spec_from_file_location(name, tools_dir / (name + ".py"))
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module

        recovery = load("rebuild-search")
        replica = load("replicate-archive")
        pins = recovery.pins
        coverage = runpy.run_path(str(tool_path("publish/coverage.py")))["build_committed_coverage"]
        root = Path(self.temp.name)
        source = root / "originals"
        retained = root / "preservation"
        restored = root / "restored"
        reset = "2025-06-18"

        # Model the entire available lifetime of a small synthetic reset:
        # the first export starts at ledger 2 and the last ends at ledger 4.
        first, _, _ = ordered_fixture(sequence=2)
        first.v0.tx_processing[0].tx_apply_processing = v3(
            [], [struct.pack(">III", 0, 0, 1) + bytes([11]) * 32
                 + struct.pack(">IIIII", 2, 0, 0, 3, 7)])
        raw = {2: hashed_metadata(first)}
        previous = first
        for sequence in (3, 4):
            meta, _, _ = ordered_fixture(sequence=sequence)
            meta.v0.ledger_header.header.previous_ledger_hash = previous.v0.ledger_header.hash
            meta.v0.tx_set.previous_ledger_hash = previous.v0.ledger_header.hash
            raw[sequence] = hashed_metadata(meta)
            previous = meta

        entries = []
        for start, end in ((2, 3), (4, 4)):
            artifact, manifest = self.batch(
                start, end, [raw[n] for n in range(start, end + 1)], reset, partition=True)
            key = "FFFFFFFF--0-63/" + artifact.name
            artifact_path, manifest_path = pins.backup_paths(reset, key)
            (source / artifact_path).parent.mkdir(parents=True)
            artifact.rename(source / artifact_path)
            manifest.rename(source / manifest_path)
            entries.append({"reset_date": reset, "key": key,
                            "artifact_sha256": backref.file_digest(source / artifact_path),
                            "manifest_sha256": backref.file_digest(source / manifest_path)})
        catalog = root / "trusted-pins.json"
        catalog.write_text(json.dumps({"schema": pins.SCHEMA, "entries": entries}),
                           encoding="utf-8")
        digest = backref.file_digest(catalog)
        expected_paths = {path for entry in entries
                          for path in pins.backup_paths(reset, entry["key"])}
        original_bytes = {path: (source / path).read_bytes() for path in expected_paths}
        self.assertEqual(replica.replicate(source, retained, catalog, digest)["failed"], 0)

        tables = ("ingested_batches", "ingested_ledgers", "ingested_archive_statistics",
                  "ingested_projection_version", "account_ledger_activity",
                  "account_transaction_activity", "muxed_account_ledger_activity",
                  "muxed_account_transaction_activity", "contract_ledger_activity",
                  "contract_transaction_activity")

        def reconstruct(archive_root, indexes):
            import psycopg
            schema = sql.Identifier("reset_recovery_" + uuid4().hex)
            with psycopg.connect(DSN, autocommit=True) as db:
                db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
                try:
                    db.execute(sql.SQL("SET search_path TO {}").format(schema))
                    migrate(db)
                    ingestion.initialize(db)
                    self.assertTrue(all(db.execute("SELECT count(*) FROM " + table)
                                        .fetchone()[0] == 0
                                        for table in tables if table != "ingested_projection_version"))
                    self.assertEqual(pins.verify_catalog(archive_root, catalog, digest)["failed"], 0)
                    for entry in entries:
                        artifact, manifest = pins.backup_paths(reset, entry["key"])
                        result = ingestion.ingest(
                            db, archive_root / artifact, archive_root / manifest,
                            pin_catalog=catalog, pin_catalog_sha256=digest, index_activity=True)
                        self.assertEqual(result["independent_verification"]["independent_digest"]
                                         ["status"], "pinned-byte-match")
                    rows = {table: set(db.execute("SELECT * FROM " + table).fetchall())
                            for table in tables}
                    self.assertEqual({(row[0].isoformat(), row[1], bytes(row[2]))
                                      for row in rows["ingested_ledgers"]},
                                     {(reset, sequence, payload) for sequence, payload in raw.items()})
                    self.assertEqual(len(rows["ingested_batches"]), len(entries))
                    self.assertTrue(rows["account_transaction_activity"])
                    self.assertTrue(rows["contract_transaction_activity"])
                    self.assertEqual(coverage(db)["resets"],
                                     [{"reset_date": reset, "ranges": [[2, 4]]}])
                    totals = ingestion.archive_summary(db)["totals"]
                    self.assertEqual(totals["ledgers"], 3)
                    self.assertEqual(totals["transactions"], 6)
                    self.assertEqual(totals["operations"], 9)
                    transactions = [read_ordered_transactions(db, reset, seq) for seq in raw]
                    report = recovery.rebuild(archive_root, indexes, catalog, digest)
                    self.assertEqual(report["batch_count"], 2)
                    self.assertEqual(report["ledger_occurrences"], 3)
                    index_bytes = {p.relative_to(indexes): p.read_bytes()
                                   for p in indexes.rglob("*") if p.is_file()}
                    return rows, totals, transactions, report, index_bytes
                finally:
                    db.execute("RESET search_path")
                    db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))

        with patch.object(ingestion.archive, "request",
                          side_effect=AssertionError("unexpected upstream access")):
            baseline_indexes = root / "initial-indexes"
            baseline = reconstruct(source, baseline_indexes)
            # The initial schema is already gone. Lose both original working
            # artifacts and search projections; only the preservation copy and
            # independent pin catalog are usable as recovery inputs.
            shutil.rmtree(source)
            shutil.rmtree(baseline_indexes)
            self.assertEqual(replica.replicate(retained, restored, catalog, digest)["failed"], 0)
            self.assertEqual(reconstruct(restored, root / "recovered-indexes"), baseline)

        for directory in (retained, restored):
            self.assertEqual({p.relative_to(directory): p.read_bytes()
                              for p in directory.rglob("*") if p.is_file()}, original_bytes)

    def test_incremental_imports_in_both_chronological_orders(self):
        import runpy
        from psycopg import sql
        from uuid import uuid4
        from archive_statistics import read_archive_statistics
        from tests.ledger.test_order import ordered_fixture

        publish = runpy.run_path(str(tool_path("publish/coverage.py")))["build_committed_coverage"]
        old, new = "2025-06-18", "2025-08-14"
        raw = {sequence: hashed_metadata(ordered_fixture(sequence=sequence)[0])
               for sequence in (2, 3, 4, 6)}
        batches = (self.batch(2, 3, [raw[2], raw[3]], old),
                   self.batch(3, 4, [raw[3], raw[4]], old),
                   self.batch(6, 6, [raw[6]], old),
                   self.batch(2, 2, [raw[2]], new))
        identities = ({(old, 2), (old, 3)}, {(old, 3), (old, 4)},
                      {(old, 6)}, {(new, 2)})
        original_files = [path.read_bytes() for pair in batches for path in pair]

        def snapshot():
            with self.db.transaction():
                return (
                    set(self.db.execute("SELECT * FROM ingested_batches").fetchall()),
                    set(self.db.execute("SELECT * FROM ingested_ledgers").fetchall()),
                )

        self.db.autocommit = True
        final = []
        for order in (range(len(batches)), reversed(range(len(batches)))):
            schema = sql.Identifier("import_order_" + uuid4().hex)
            self.db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
            self.addCleanup(self.db.execute, sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
            self.db.execute(sql.SQL("SET search_path TO {}").format(schema))
            ingestion.initialize(self.db)
            seen = set()
            previous = snapshot()
            self.assertEqual(previous, (set(), set()))
            for index in order:
                with self.subTest(order=len(final), batch=index):
                    ingestion.ingest(self.db, *batches[index])
                    seen.update(identities[index])
                    current = snapshot()
                    self.assertTrue(all(before <= after for before, after in zip(previous, current)))
                    self.assertEqual(len(current[0]), len(previous[0]) + 1)
                    self.assertEqual({(row[0].isoformat(), row[1], bytes(row[2]))
                                      for row in current[1]},
                                     {(reset, seq, raw[seq]) for reset, seq in seen})
                    coverage = publish(self.db)
                    covered = {(row["reset_date"], seq) for row in coverage["resets"]
                               for first, last in row["ranges"]
                               for seq in range(first, last + 1)}
                    self.assertEqual(covered, seen)
                    stats = read_archive_statistics(self.db)
                    ingestion.ingest(self.db, *batches[index])
                    self.assertEqual(snapshot(), current)
                    self.assertEqual(publish(self.db), coverage)
                    self.assertEqual(read_archive_statistics(self.db), stats)
                    previous = current
            self.assertEqual(publish(self.db)["resets"], [
                {"reset_date": old, "ranges": [[2, 4], [6, 6]]},
                {"reset_date": new, "ranges": [[2, 2]]},
            ])
            final.append((snapshot(), read_archive_statistics(self.db),
                          ingestion.archive_summary(self.db)["totals"]))
        self.assertEqual(final[0], final[1])
        self.assertEqual([path.read_bytes() for pair in batches for path in pair], original_files)

    def test_incremental_account_and_contract_activity(self):
        from psycopg import sql
        from uuid import uuid4
        from unittest.mock import patch
        from activity_associations import generate_activity
        from database_migrations import migrate
        from tests.ledger.test_order import ordered_fixture
        from tests.test_event_order import v3

        # Keep the normalized schema independent of standalone ingestion tests.
        schema = sql.Identifier("activity_" + uuid4().hex)
        self.db.autocommit = True
        self.db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.addCleanup(self.db.execute, sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        self.db.execute(sql.SQL("SET search_path TO {}").format(schema))
        migrate(self.db)
        ingestion.initialize(self.db)
        reset = "2025-06-18"
        other = "2025-08-14"
        contract = bytes([11]) * 32
        first, _, _ = ordered_fixture(sequence=2)
        first.v0.tx_processing[0].tx_apply_processing = v3(
            [], [struct.pack(">III", 0, 0, 1) + contract
                 + struct.pack(">IIIII", 2, 0, 0, 3, 7)])
        first_raw = hashed_metadata(first)
        second, _, _ = ordered_fixture(sequence=3)
        second.v0.ledger_header.header.previous_ledger_hash = first.v0.ledger_header.hash
        second.v0.tx_set.previous_ledger_hash = first.v0.ledger_header.hash
        second_raw = hashed_metadata(second)
        third, _, _ = ordered_fixture(sequence=4)
        third.v0.ledger_header.header.previous_ledger_hash = second.v0.ledger_header.hash
        third.v0.tx_set.previous_ledger_hash = second.v0.ledger_header.hash
        third_raw = hashed_metadata(third)

        tables = ("account_ledger_activity", "account_transaction_activity",
                  "muxed_account_ledger_activity", "muxed_account_transaction_activity",
                  "contract_ledger_activity", "contract_transaction_activity")

        def snapshot():
            return tuple(set(self.db.execute("SELECT * FROM " + table).fetchall())
                         for table in tables)

        def markers():
            return self.db.execute(
                "SELECT reset_date::text, sequence, activity_indexed FROM ingested_ledgers "
                "ORDER BY reset_date, sequence").fetchall()

        # Legacy import without normalized publication, then append newer coverage.
        ingestion.ingest(self.db, *self.batch(2, 2, [first_raw], reset))
        self.assertEqual(snapshot(), (set(),) * len(tables))
        ingestion.ingest(self.db, *self.batch(4, 4, [third_raw], reset), index_activity=True)
        self.assertEqual(markers(), [(reset, 2, False), (reset, 4, True)])
        previous = snapshot()
        self.assertTrue(previous[0])
        self.assertEqual(ingestion.update_activity(self.db, limit=1), {"ledgers_indexed": 1})
        self.assertEqual(ingestion.update_activity(self.db), {"ledgers_indexed": 0})
        self.assertTrue(all(before <= after for before, after in zip(previous, snapshot())))

        # Fill a gap, retry an overlap, and import identical positions in another reset.
        ingestion.ingest(self.db, *self.batch(2, 3, [first_raw, second_raw], reset),
                         index_activity=True)
        with patch.object(ingestion, "generate_activity", side_effect=AssertionError("reindexed")):
            ingestion.ingest(self.db, *self.batch(2, 3, [first_raw, second_raw], reset),
                             index_activity=True)
        ingestion.ingest(self.db, *self.batch(2, 2, [first_raw], other), index_activity=True)
        self.assertEqual(markers(), [(reset, 2, True), (reset, 3, True),
                                     (reset, 4, True), (other, 2, True)])
        expected = [set() for _ in tables]
        from datetime import date
        for reset_name, meta in ((reset, first), (reset, second),
                                 (reset, third), (other, first)):
            identity = (date.fromisoformat(reset_name), meta.v0.ledger_header.header.ledger_seq.uint32)
            activity = generate_activity(meta, identity[0])
            for ledger_index, tx_index, field in ((0, 1, "accounts"),
                                                   (4, 5, "contracts")):
                expected[ledger_index].update((*identity, key)
                                              for key in getattr(activity.references, field))
                expected[tx_index].update((*identity, tx.transaction_index, key)
                    for tx in activity.transactions for key in getattr(tx.references, field))
            expected[2].update((*identity, key, muxed_id)
                               for key, muxed_id in activity.references.muxed_accounts)
            expected[3].update((*identity, tx.transaction_index, key, muxed_id)
                               for tx in activity.transactions
                               for key, muxed_id in tx.references.muxed_accounts)
        self.assertEqual(snapshot(), tuple(expected))
        self.assertTrue(expected[4])
        self.assertTrue(expected[5])

        # A late index failure must roll back source rows, references, and markers.
        def source_counts():
            return tuple(self.db.execute("SELECT count(*) FROM " + table).fetchone()[0]
                         for table in ("ingested_batches", "ingested_ledgers"))

        before = snapshot(), markers(), source_counts()
        original = ingestion.persist_activity

        def fail_after_write(connection, activity):
            original(connection, activity)
            raise RuntimeError("index failure")

        with patch.object(ingestion, "persist_activity", side_effect=fail_after_write):
            with self.assertRaisesRegex(RuntimeError, "index failure"):
                ingestion.ingest(self.db, *self.batch(4, 4, [third_raw], other),
                                 index_activity=True)
        self.assertEqual((snapshot(), markers(), source_counts()), before)

    def test_publish_coverage_only_after_commit(self):
        import psycopg
        import runpy
        from unittest.mock import patch

        publish = runpy.run_path(str(tool_path("publish/coverage.py")))["build_committed_coverage"]
        with psycopg.connect(DSN) as reader:
            self.assertEqual(publish(reader)["resets"], [])
            verify = ingestion.archive.verify_sequences
            observed = []

            def inspect(*args, on_record, **kwargs):
                def store(record):
                    on_record(record)
                    observed.append(publish(reader)["resets"])
                    with self.assertRaisesRegex(ValueError, "idle connection"):
                        publish(self.db)
                return verify(*args, on_record=store, **kwargs)

            with patch.object(ingestion.archive, "verify_sequences", inspect):
                ingestion.ingest(self.db, *self.batch(2, 3, [record(2), record(3)]))
            self.assertEqual(observed, [[], []])
            expected = [{"reset_date": "2025-06-18", "ranges": [[2, 3]]}]
            self.assertEqual(publish(reader)["resets"], expected)
            with self.assertRaises(ValueError):
                ingestion.ingest(self.db, *self.batch(4, 5, [record(4), record(5)[:-1]]))
            self.assertEqual(publish(reader)["resets"], expected)

            # A deferred constraint trigger fails at commit, after all rows
            # have been inserted. It must not publish the claimed batch.
            with self.db.transaction():
                self.db.execute("""
                    CREATE FUNCTION reject_coverage_commit() RETURNS trigger
                    LANGUAGE plpgsql AS $coverage$
                    BEGIN RAISE EXCEPTION 'reject commit'; END;
                    $coverage$""")
                self.db.execute("""
                    CREATE CONSTRAINT TRIGGER reject_coverage_commit
                    AFTER INSERT ON ingested_batches DEFERRABLE INITIALLY DEFERRED
                    FOR EACH ROW EXECUTE FUNCTION reject_coverage_commit()""")
            try:
                with self.assertRaises(psycopg.errors.RaiseException):
                    ingestion.ingest(self.db, *self.batch(4, 4, [record(4)]))
                self.assertEqual(publish(reader)["resets"], expected)
            finally:
                with self.db.transaction():
                    self.db.execute("DROP TRIGGER reject_coverage_commit ON ingested_batches")
                    self.db.execute("DROP FUNCTION reject_coverage_commit()")

            pair = self.batch(3, 4, [record(3), record(4)])
            ingestion.ingest(self.db, *pair)
            ingestion.ingest(self.db, *pair)
            ingestion.ingest(self.db, *self.batch(6, 6, [record(6)]))
            ingestion.ingest(self.db, *self.batch(2, 2, [record(2)], "2025-08-14"))
            self.assertEqual(publish(reader)["resets"], [
                {"reset_date": "2025-06-18", "ranges": [[2, 4], [6, 6]]},
                {"reset_date": "2025-08-14", "ranges": [[2, 2]]},
            ])

    def test_migrations_preserve_previously_ingested_batches(self):
        from database_migrations import MIGRATION_DIRECTORY, load_migrations, migrate
        from ledger_order import read_ordered_transactions
        from tests.ledger.test_order import ordered_fixture

        # Use the real ingestion writer in an isolated schema, including valid XDR.
        from psycopg import sql
        from uuid import uuid4
        schema = sql.Identifier("ingestion_upgrade_" + uuid4().hex)
        self.db.autocommit = True
        self.db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.addCleanup(self.db.execute, sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        self.db.execute(sql.SQL("SET search_path TO {}").format(schema))
        ingestion.initialize(self.db)
        migrations = load_migrations()
        with tempfile.TemporaryDirectory() as directory:
            for migration in migrations[:13]:
                (Path(directory) / migration.name).write_bytes(
                    (MIGRATION_DIRECTORY / migration.name).read_bytes())
            self.assertEqual(migrate(self.db, directory), list(range(1, 14)))
            pairs = []
            for reset, reverse in (("2025-06-18", True), ("2025-08-14", False)):
                meta, _, order = ordered_fixture(reverse=reverse)
                pair = self.batch(2, 2, [hashed_metadata(meta)], reset)
                ingestion.ingest(self.db, *pair)
                pairs.append((reset, pair, order))

            def snapshot():
                return tuple(self.db.execute(
                    "SELECT * FROM " + table + " ORDER BY reset_date, " + key
                ).fetchall() for table, key in (
                    ("ingested_batches", "source_key"), ("ingested_ledgers", "sequence")))

            before = snapshot()
            self.assertEqual(tuple(map(len, before)), (2, 2))
            self.assertEqual(migrate(self.db), [m.version for m in migrations[13:]])
            self.assertEqual(snapshot(), before)
            self.assertEqual(migrate(self.db), [])
            ingestion.initialize(self.db)
            for reset, pair, order in pairs:
                rows = read_ordered_transactions(self.db, reset, 2)
                self.assertEqual([row.transaction_hash for row in rows], order)
                ingestion.ingest(self.db, *pair)
            self.assertEqual(snapshot(), before)

    def test_extract_headers_from_ingested_reset_histories(self):
        from hashlib import sha256
        from ledger_headers import read_ledger_header
        from tests.ledger.test_header_hash import HEADER, meta_record

        for reset, version, protocol in (("2025-06-18", 0, 22), ("2025-08-14", 2, 23)):
            raw = struct.pack(">I", protocol) + HEADER[4:]
            entry = sha256(raw).digest() + raw + bytes(4)
            pair = self.batch(42, 42, [meta_record(version, entry)], reset)
            ingestion.ingest(self.db, *pair)
            ingestion.ingest(self.db, *pair)
            with self.db.transaction():
                header = read_ledger_header(self.db, reset, 42)
                self.assertEqual(header.header_xdr, raw)
                self.assertEqual(header.ledger_hash, sha256(raw).digest())
                self.assertEqual(header.ledger_version, protocol)
                self.assertIsNone(read_ledger_header(self.db, reset, 43))
        self.assertEqual(self.counts(), (2, 2))

    def test_extract_original_changes_from_retained_reset_histories(self):
        from ledger_changes import extract_ledger_changes, read_ledger_changes
        from tests.ledger.test_changes import change_fixture

        for reset, version in (("2025-06-18", 0), ("2025-08-14", 2)):
            meta = change_fixture(version=version)
            pair = self.batch(2, 2, [hashed_metadata(meta)], reset)
            ingestion.ingest(self.db, *pair)
            ingestion.ingest(self.db, *pair)
            with self.db.transaction():
                self.assertEqual(read_ledger_changes(self.db, reset, 2),
                                 extract_ledger_changes(meta))
                self.assertIsNone(read_ledger_changes(self.db, reset, 3))
        self.assertEqual(self.counts(), (2, 2))

    def test_archive_summary_tracks_only_committed_unique_records(self):
        from datetime import datetime
        from tests.ledger.test_order import ordered_fixture
        from tests.test_event_order import event, diagnostic, v3, v4
        import psycopg
        from unittest.mock import patch

        def totals():
            with psycopg.connect(DSN) as reader:
                summary = ingestion.archive_summary(reader)
            self.assertEqual(summary["schema"], "stellar-testnet-import-totals-v1")
            self.assertEqual(datetime.fromisoformat(summary["as_of"]).utcoffset().total_seconds(), 0)
            return tuple(summary["totals"][key] for key in
                         ("ledgers", "transactions", "operations", "contract_events"))

        self.assertEqual(totals(), (0, 0, 0, 0))
        meta, _, _ = ordered_fixture(sequence=2, version=2)
        meta.v2.tx_processing[0].tx_apply_processing = v3(
            [event(7), event(7)], [diagnostic(8, True)])
        meta.v2.tx_processing[1].tx_apply_processing = v4(
            [[event(9)]], [(0, event(10, 0))], [diagnostic(11, False)])
        payload = hashed_metadata(meta)
        pair = self.batch(2, 3, [payload, record(3)])
        verify = ingestion.archive.verify_sequences
        observed = []

        def inspect(*args, on_record, **kwargs):
            def store(record):
                on_record(record)
                observed.append(totals())
                with self.assertRaisesRegex(ValueError, "idle connection"):
                    ingestion.archive_summary(self.db)
            return verify(*args, on_record=store, **kwargs)

        with patch.object(ingestion.archive, "verify_sequences", inspect):
            ingestion.ingest(self.db, *pair)
        self.assertEqual(observed, [(0, 0, 0, 0), (0, 0, 0, 0)])
        self.assertEqual(totals(), (2, 2, 3, 4))
        ingestion.ingest(self.db, *pair)
        ingestion.ingest(self.db, *self.batch(3, 4, [record(3), record(4)]))
        self.assertEqual(totals(), (3, 2, 3, 4))
        ingestion.ingest(self.db, *self.batch(2, 2, [payload], "2025-08-14"))
        self.assertEqual(totals(), (4, 4, 6, 8))
        with self.assertRaises(ValueError):
            ingestion.ingest(self.db, *self.batch(5, 6, [record(5), record(6)[:-1]]))
        self.assertEqual(totals(), (4, 4, 6, 8))

        # Simulate upgrading an existing database without the count columns.
        with self.db.transaction():
            for column in ("transaction_count", "operation_count", "contract_event_count"):
                self.db.execute(f"ALTER TABLE ingested_ledgers DROP COLUMN {column}")
        ingestion.initialize(self.db)
        ingestion.initialize(self.db)
        self.assertEqual(totals(), (4, 4, 6, 8))

    def statistics(self):
        from archive_statistics import read_archive_statistics
        import psycopg
        with psycopg.connect(DSN) as reader:
            return read_archive_statistics(reader)

    def test_import_growth_baseline_append_retry_and_rollback(self):
        from archive_statistics import GROWTH_FIELDS, read_import_growth
        import psycopg

        def history(**options):
            with psycopg.connect(DSN) as reader:
                return read_import_growth(reader, **options)

        self.assertEqual(history()["totals"], dict.fromkeys(GROWTH_FIELDS, 0))
        first = self.batch(2, 3, [record(2), record(3)])
        overlap = self.batch(3, 4, [record(3), record(4)])
        other = self.batch(2, 2, [record(2)], "2025-08-14")
        ingestion.ingest(self.db, *first)
        # An upgrade records the already existing archive as a baseline, not
        # invented historical imports. Reinitialization must not duplicate it.
        with self.db.transaction():
            self.db.execute("DROP TABLE ingested_archive_growth")
        ingestion.initialize(self.db)
        ingestion.initialize(self.db)
        baseline = history()["entries"][0]
        self.assertEqual(baseline["kind"], "baseline")
        self.assertEqual(baseline["growth"]["ledger_count"], 2)
        self.assertIsNone(baseline["source_key"])
        ingestion.ingest(self.db, *first)
        self.assertEqual(history()["entries"], [baseline])
        ingestion.ingest(self.db, *overlap)
        ingestion.ingest(self.db, *other)
        before = history()
        self.assertEqual([row["kind"] for row in before["entries"]],
                         ["import", "import", "baseline"])
        self.assertEqual(before["entries"][1]["growth"]["ledger_count"], 1)
        self.assertEqual(before["entries"][2], baseline)
        self.assertEqual(before["totals"], {field: sum(row[field] for row in self.statistics())
                                          for field in GROWTH_FIELDS})
        first_page = history(limit=1)
        self.assertEqual(first_page["entries"], before["entries"][:1])
        self.assertEqual(history(before=first_page["next_before"])["entries"],
                         before["entries"][1:])
        with self.assertRaises(ValueError):
            ingestion.ingest(self.db, *self.batch(5, 6, [record(5), record(6)[:-1]]))
        self.assertEqual(history(), before)
        ingestion.rebuild_derived(self.db)
        self.assertEqual(history(), before)

    def test_incremental_statistics_retry_overlap_and_backfill(self):
        from tests.ledger.test_order import ordered_fixture
        raw = hashed_metadata(ordered_fixture(sequence=2)[0])
        first = self.batch(2, 3, [raw, record(3)])
        overlap = self.batch(3, 4, [record(3), record(4)])
        other = self.batch(2, 2, [raw], "2025-08-14")
        self.assertEqual(self.statistics(), [])
        for pair in (first, first, overlap, other):
            ingestion.ingest(self.db, *pair)
        expected = [
            {"reset_date": "2025-06-18", "batch_count": 2,
             "compressed_bytes": first[0].stat().st_size + overlap[0].stat().st_size,
             "ledger_count": 3, "close_meta_bytes": len(raw) + len(record(3)) + len(record(4)),
             "transaction_count": 2, "operation_count": 3, "contract_event_count": 0},
            {"reset_date": "2025-08-14", "batch_count": 1,
             "compressed_bytes": other[0].stat().st_size,
             "ledger_count": 1, "close_meta_bytes": len(raw),
             "transaction_count": 2, "operation_count": 3, "contract_event_count": 0},
        ]
        self.assertEqual(self.statistics(), expected)
        # Simulate an upgrade from a populated pre-statistics database.
        with self.db.transaction():
            self.db.execute("DROP TABLE ingested_archive_statistics")
        ingestion.initialize(self.db)
        self.assertEqual(self.statistics(), expected)
        ingestion.initialize(self.db)
        self.assertEqual(self.statistics(), expected)
        ingestion.ingest(self.db, *first)
        self.assertEqual(self.statistics(), expected)

    def test_rebuild_derived_preserves_evidence_and_reset_identity(self):
        from tests.ledger.test_order import ordered_fixture

        raw = hashed_metadata(ordered_fixture(sequence=2)[0])
        pairs = (self.batch(2, 3, [raw, record(3)]),
                 self.batch(3, 4, [record(3), record(4)]),
                 self.batch(2, 2, [record(2)], "2025-08-14"))
        for pair in pairs:
            ingestion.ingest(self.db, *pair)
        original_files = [path.read_bytes() for pair in pairs for path in pair]

        def snapshot():
            with self.db.transaction():
                return (self.db.execute("SELECT * FROM ingested_batches "
                                        "ORDER BY reset_date, source_key").fetchall(),
                        self.db.execute("SELECT * FROM ingested_ledgers "
                                        "ORDER BY reset_date, sequence").fetchall())

        original = snapshot()
        totals = self.statistics()
        with self.db.transaction():
            self.db.execute("UPDATE ingested_ledgers SET protocol_version = 0, "
                            "transaction_count = 99, operation_count = 98, contract_event_count = 97 "
                            "WHERE reset_date = DATE '2025-06-18' AND sequence = 2")
            self.db.execute("UPDATE ingested_archive_statistics SET transaction_count = 123")
        self.assertEqual(ingestion.rebuild_derived(self.db),
                         {"ledgers_checked": 4, "ledgers_corrected": 1})
        self.assertEqual(snapshot(), original)
        self.assertEqual(self.statistics(), totals)
        self.assertEqual([path.read_bytes() for pair in pairs for path in pair], original_files)
        self.assertEqual(ingestion.rebuild_derived(self.db),
                         {"ledgers_checked": 4, "ledgers_corrected": 0})
        for pair in pairs:
            ingestion.ingest(self.db, *pair)
        self.assertEqual(snapshot(), original)
        self.assertEqual(self.statistics(), totals)

    def test_projection_version_upgrade_preserves_original_evidence(self):
        from psycopg import sql
        from uuid import uuid4
        from unittest.mock import patch

        schema = sql.Identifier("projection_upgrade_" + uuid4().hex)
        self.db.autocommit = True
        self.db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.addCleanup(self.db.execute, sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        self.db.execute(sql.SQL("SET search_path TO {}").format(schema))
        ingestion.initialize(self.db)
        first = self.batch(2, 3, [record(2), record(3)])
        second = self.batch(2, 2, [record(2)], "2025-08-14")
        for pair in (first, second):
            ingestion.ingest(self.db, *pair)

        def evidence():
            return (self.db.execute("SELECT * FROM ingested_batches ORDER BY reset_date, source_key").fetchall(),
                    self.db.execute("SELECT reset_date, sequence, close_meta FROM ingested_ledgers "
                                    "ORDER BY reset_date, sequence").fetchall(),
                    [path.read_bytes() for pair in (first, second) for path in pair])

        original = evidence()
        version = ingestion.PROJECTION_VERSION
        self.assertEqual(ingestion.projection_status(self.db),
                         {"stored_version": version, "supported_version": version})
        # An older, unversioned installation is not silently certified.
        self.db.execute("DROP TABLE ingested_projection_version")
        ingestion.initialize(self.db)
        self.assertEqual(ingestion.projection_status(self.db)["stored_version"], 0)
        with self.assertRaises(ingestion.ProjectionVersionMismatch):
            ingestion.ingest(self.db, *first)
        self.assertFalse((first[0].parent / ".ledger-quarantine").exists())
        ingestion.rebuild_derived(self.db)
        self.assertEqual(ingestion.projection_status(self.db)["stored_version"], version)

        with patch.object(ingestion, "PROJECTION_VERSION", version + 1):
            with self.assertRaises(ingestion.ProjectionVersionMismatch):
                ingestion.ingest(self.db, *first)
            self.db.execute("UPDATE ingested_ledgers SET transaction_count = 99 WHERE sequence = 2")
            self.db.execute("UPDATE ingested_ledgers SET close_meta = %s WHERE sequence = 3",
                            (record(4),))
            with self.assertRaises(ValueError):
                ingestion.rebuild_derived(self.db)
            self.assertEqual(ingestion.projection_status(self.db)["stored_version"], version)
            self.assertEqual(self.db.execute("SELECT transaction_count FROM ingested_ledgers "
                                              "WHERE sequence = 2").fetchall(), [(99,), (99,)])
            self.db.execute("UPDATE ingested_ledgers SET close_meta = %s WHERE sequence = 3",
                            (record(3),))
            ingestion.rebuild_derived(self.db)
            self.assertEqual(ingestion.projection_status(self.db)["stored_version"], version + 1)
            self.assertEqual(evidence(), original)
            ingestion.ingest(self.db, *first)
            ingestion.rebuild_derived(self.db)
            self.assertEqual(evidence(), original)
        with self.assertRaises(ingestion.ProjectionVersionMismatch):
            ingestion.rebuild_derived(self.db)
        with self.assertRaises(ingestion.ProjectionVersionMismatch):
            ingestion.ingest(self.db, *first)
        self.assertEqual(evidence(), original)

    def test_rebuild_derived_rolls_back_on_late_invalid_evidence(self):
        pair = self.batch(2, 3, [record(2), record(3)])
        ingestion.ingest(self.db, *pair)
        with self.db.transaction():
            self.db.execute("UPDATE ingested_ledgers SET transaction_count = 99 "
                            "WHERE sequence = 2")
            # Valid XDR, but not the identity recorded in this row.
            self.db.execute("UPDATE ingested_ledgers SET close_meta = %s "
                            "WHERE sequence = 3", (record(4),))
            before = self.db.execute("SELECT * FROM ingested_ledgers ORDER BY sequence").fetchall()
        totals = self.statistics()
        with self.assertRaisesRegex(ValueError, "Invalid stored ledger"):
            ingestion.rebuild_derived(self.db)
        with self.db.transaction():
            self.assertEqual(self.db.execute("SELECT * FROM ingested_ledgers "
                                             "ORDER BY sequence").fetchall(), before)
        self.assertEqual(self.statistics(), totals)
        self.assertEqual(self.counts(), (1, 2))

    def test_incremental_statistics_rollback_and_concurrent_overlap(self):
        import psycopg
        from concurrent.futures import ThreadPoolExecutor
        first = self.batch(2, 3, [record(2), record(3)])
        second = self.batch(3, 4, [record(3), record(4)])

        def ingest_pair(pair):
            with psycopg.connect(DSN) as connection:
                return ingestion.ingest(connection, *pair)

        with ThreadPoolExecutor(max_workers=2) as workers:
            futures = [workers.submit(ingest_pair, pair) for pair in (first, second)]
            for future in futures:
                future.result(timeout=30)
        before = self.statistics()
        self.assertEqual(before[0]["ledger_count"], 3)
        self.assertEqual(before[0]["batch_count"], 2)
        self.assertEqual(before[0]["compressed_bytes"],
                         first[0].stat().st_size + second[0].stat().st_size)
        with self.assertRaises(ValueError):
            ingestion.ingest(self.db, *self.batch(5, 6, [record(5), record(6)[:-1]]))
        self.assertEqual(self.statistics(), before)
        # Fail after the source rows have been inserted, during the final upsert.
        with self.db.transaction():
            self.db.execute("ALTER TABLE ingested_archive_statistics ADD CONSTRAINT "
                            "reject_four CHECK (ledger_count < 4)")
        try:
            with self.assertRaises(psycopg.errors.CheckViolation):
                ingestion.ingest(self.db, *self.batch(5, 5, [record(5)]))
            self.assertEqual(self.statistics(), before)
            self.assertEqual(self.counts(), (2, 3))
        finally:
            with self.db.transaction():
                self.db.execute("ALTER TABLE ingested_archive_statistics DROP CONSTRAINT reject_four")

    def test_existing_records_are_readable_during_additional_imports(self):
        import psycopg
        from unittest.mock import patch

        reset = "2025-06-18"
        other = "2025-08-14"
        first = record(2)
        second = record(3)
        third = record(4)
        ingestion.ingest(self.db, *self.batch(2, 2, [first], reset))
        ingestion.ingest(self.db, *self.batch(2, 2, [first], other))

        with psycopg.connect(DSN) as reader:
            def snapshot():
                with reader.transaction():
                    reader.execute("SET TRANSACTION READ ONLY")
                    reader.execute("SET LOCAL statement_timeout = '2s'")
                    return reader.execute(
                        "SELECT reset_date::text, sequence, close_meta "
                        "FROM ingested_ledgers ORDER BY reset_date, sequence"
                    ).fetchall()

            initial = [(reset, 2, first), (other, 2, first)]
            self.assertEqual(snapshot(), initial)
            original = ingestion.insert_ledger_chunk
            expected = initial
            observed = []

            def inspect(connection, reset_date, rows):
                result = original(connection, reset_date, rows)
                # Read independently after the INSERT and locking read, while
                # the import is still uncommitted. A blocked read must fail.
                self.assertEqual(snapshot(), expected)
                observed.extend(row[0] for row in rows)
                return result

            with patch.object(ingestion, "INSERT_CHUNK_ROWS", 1), patch.object(
                    ingestion, "insert_ledger_chunk", side_effect=inspect):
                # Overlap locks an existing ledger; the next chunk adds one.
                ingestion.ingest(self.db, *self.batch(2, 3, [first, second], reset))
                self.assertEqual(observed, [2, 3])
                expected = [(reset, 2, first), (reset, 3, second), (other, 2, first)]
                self.assertEqual(snapshot(), expected)

                # Reject a later valid record at the database boundary, after
                # the first chunk has actually been written and independently read.
                observed.clear()
                with self.db.transaction():
                    self.db.execute("ALTER TABLE ingested_ledgers ADD CONSTRAINT "
                                    "reject_five CHECK (sequence <> 5)")
                try:
                    with self.assertRaises(psycopg.errors.CheckViolation):
                        ingestion.ingest(self.db, *self.batch(4, 5, [third, record(5)], reset))
                    self.assertEqual(observed, [4])
                    self.assertEqual(snapshot(), expected)
                finally:
                    with self.db.transaction():
                        self.db.execute("ALTER TABLE ingested_ledgers "
                                        "DROP CONSTRAINT reject_five")

                # Retry a valid batch, then extend a different reset.
                observed.clear()
                ingestion.ingest(self.db, *self.batch(4, 4, [third], reset))
                self.assertEqual(observed, [4])
                expected = [(reset, 2, first), (reset, 3, second), (reset, 4, third),
                            (other, 2, first)]
                self.assertEqual(snapshot(), expected)
                observed.clear()
                ingestion.ingest(self.db, *self.batch(2, 3, [first, second], other))
                self.assertEqual(observed, [2, 3])
                self.assertEqual(snapshot(), expected + [(other, 3, second)])

    def test_commit_retry_overlap_and_reset_identity(self):
        pair = self.batch(2, 3, [record(2), record(3)])
        self.assertEqual(ingestion.ingest(self.db, *pair)["ledger_count"], 2)
        self.assertEqual(self.counts(), (1, 2))
        ingestion.ingest(self.db, *pair)
        self.assertEqual(self.counts(), (1, 2))
        ingestion.ingest(self.db, *self.batch(3, 4, [record(3), record(4)]))
        self.assertEqual(self.counts(), (2, 3))
        ingestion.ingest(self.db, *self.batch(2, 3, [record(2), record(3)], "2025-08-14"))
        self.assertEqual(self.counts(), (3, 5))

    def test_bulk_chunks_retry_and_late_conflict(self):
        from unittest.mock import patch

        pair = self.batch(2, 6, [record(i) for i in range(2, 7)])
        chunks = []
        original = ingestion.insert_ledger_chunk

        def capture(connection, reset, rows):
            chunks.append([row[0] for row in rows])
            return original(connection, reset, rows)

        with patch.object(ingestion, "INSERT_CHUNK_ROWS", 2), patch.object(
                ingestion, "insert_ledger_chunk", side_effect=capture):
            ingestion.ingest(self.db, *pair)
            self.assertEqual(chunks, [[2, 3], [4, 5], [6]])
            chunks.clear()
            ingestion.ingest(self.db, *pair)
            self.assertEqual(chunks, [[2, 3], [4, 5], [6]])
            self.assertEqual(self.counts(), (1, 5))
            self.assertEqual(self.statistics()[0]["ledger_count"], 5)
            self.assertEqual(self.statistics()[0]["batch_count"], 1)
            with self.db.transaction():
                self.db.execute("TRUNCATE ingested_batches, ingested_ledgers, ingested_archive_statistics, ingested_archive_growth")
            ingestion.ingest(self.db, *self.batch(6, 6, [record(6)]))
            with self.db.transaction():
                self.db.execute("UPDATE ingested_ledgers SET close_meta = %s "
                                "WHERE sequence = 6", (b"old",))
            before = self.statistics()
            # New rows in earlier chunks must roll back when a later
            # chunk detects conflicting existing history.
            chunks.clear()
            with self.assertRaisesRegex(ValueError, "ledger 6"):
                ingestion.ingest(self.db, *self.batch(2, 7, [record(i) for i in range(2, 8)]))
            self.assertEqual(chunks, [[2, 3], [4, 5], [6, 7]])
            self.assertEqual(self.counts(), (1, 1))
            self.assertEqual(self.statistics(), before)
            with self.db.transaction():
                self.assertEqual(self.db.execute(
                    "SELECT sequence, close_meta FROM ingested_ledgers").fetchall(),
                    [(6, b"old")])

    def test_byte_limit_and_single_large_ledger(self):
        from unittest.mock import patch

        payloads = [record(i) for i in range(2, 5)]
        chunks = []
        original = ingestion.insert_ledger_chunk

        def capture(connection, reset, rows):
            chunks.append([row[0] for row in rows])
            return original(connection, reset, rows)

        with patch.object(ingestion, "INSERT_CHUNK_BYTES", len(payloads[0]) + 1), patch.object(
                ingestion, "insert_ledger_chunk", side_effect=capture):
            ingestion.ingest(self.db, *self.batch(2, 4, payloads))
            self.assertEqual(chunks, [[2], [3], [4]])
        with patch.object(ingestion, "INSERT_CHUNK_BYTES", 1), patch.object(
                ingestion, "insert_ledger_chunk", side_effect=capture):
            chunks.clear()
            ingestion.ingest(self.db, *self.batch(2, 4, payloads))
            self.assertEqual(chunks, [[2], [3], [4]])
        self.assertEqual(self.counts(), (1, 3))

    def test_bulk_rejects_conflicting_projected_counts(self):
        pair = self.batch(2, 3, [record(2), record(3)])
        ingestion.ingest(self.db, *pair)
        with self.db.transaction():
            self.db.execute("UPDATE ingested_ledgers SET transaction_count = 1 WHERE sequence = 3")
        with self.assertRaisesRegex(ValueError, "ledger 3"):
            ingestion.ingest(self.db, *pair)
        self.assertEqual(self.counts(), (1, 2))

    def test_protocol_versions_across_resets_and_upgrades(self):
        from stellar_sdk import xdr
        from tests.ledger.test_order import ordered_fixture
        from ledger_order import read_ordered_transactions

        def payload(sequence, protocol, version):
            meta, _, _ = ordered_fixture(sequence=sequence, version=version)
            getattr(meta, f"v{version}").ledger_header.header.ledger_version = xdr.Uint32(protocol)
            return hashed_metadata(meta)

        pair = self.batch(2, 3, [payload(2, 22, 1), payload(3, 23, 2)])
        ingestion.ingest(self.db, *pair)
        ingestion.ingest(self.db, *pair)
        ingestion.ingest(self.db, *self.batch(2, 2, [payload(2, 4294967295, 0)], "2025-08-14"))
        with self.db.transaction():
            self.assertEqual(self.db.execute("SELECT sequence, protocol_version FROM ingested_ledgers "
                "ORDER BY reset_date, sequence").fetchall(), [(2, 22), (3, 23), (2, 4294967295)])
            rows = read_ordered_transactions(self.db, "2025-06-18", 3)
            self.assertTrue(rows)
            self.assertTrue(all(row.protocol_version == 23 for row in rows))
            self.assertTrue(all(op.protocol_version == 23 for row in rows for op in row.operations))
            self.db.execute("ALTER TABLE ingested_ledgers DROP COLUMN protocol_version")
        ingestion.initialize(self.db)
        ingestion.initialize(self.db)
        with self.db.transaction():
            self.assertEqual(self.db.execute("SELECT sequence, protocol_version FROM ingested_ledgers "
                "ORDER BY reset_date, sequence").fetchall(), [(2, 22), (3, 23), (2, 4294967295)])
            self.db.execute("UPDATE ingested_ledgers SET protocol_version = 24 WHERE sequence = 3")
            with self.assertRaisesRegex(ValueError, "protocol version"):
                read_ordered_transactions(self.db, "2025-06-18", 3)
        with self.assertRaisesRegex(ValueError, "Conflicting reset-qualified ledger"):
            ingestion.ingest(self.db, *pair)

    def test_reset_and_ledger_indexes_on_existing_database(self):
        # Reinitializing an older installation adds the batch index without
        # dropping records; the exact ledger lookup uses its existing PK.
        ingestion.ingest(self.db, *self.batch(2, 3, [record(2), record(3)]))
        ingestion.ingest(self.db, *self.batch(2, 3, [record(2), record(3)], "2025-08-14"))
        with self.db.transaction():
            self.db.execute("DROP INDEX ingested_batches_reset_range_idx")
        ingestion.initialize(self.db)
        ingestion.initialize(self.db)
        with self.db.transaction():
            self.db.execute("SET LOCAL enable_seqscan = off")
            for query, name in (
                ("SELECT close_meta FROM ingested_ledgers "
                 "WHERE reset_date = DATE '2025-06-18' AND sequence = 3",
                 "ingested_ledgers_pkey"),
                ("SELECT source_key FROM ingested_batches "
                 "WHERE reset_date = DATE '2025-06-18' "
                 "AND first_ledger <= 3 AND last_ledger >= 3",
                 "ingested_batches_reset_range_idx"),
            ):
                plan = self.db.execute("EXPLAIN " + query).fetchall()
                self.assertIn(name, "\n".join(row[0] for row in plan))
                self.assertEqual(len(self.db.execute(query).fetchall()), 1)
        self.assertEqual(self.counts(), (2, 4))

    def test_transaction_and_operation_order_round_trip(self):
        from ledger_order import read_ordered_transactions
        from tests.ledger.test_order import ordered_fixture
        first, _, first_order = ordered_fixture(reverse=True)
        second, _, second_order = ordered_fixture(reverse=False)
        for reset, meta in (("2025-06-18", first), ("2025-08-14", second)):
            ingestion.ingest(self.db, *self.batch(2, 2, [hashed_metadata(meta)], reset))
        with self.db.transaction():
            a = read_ordered_transactions(self.db, "2025-06-18", 2)
            b = read_ordered_transactions(self.db, "2025-08-14", 2)
            self.assertEqual([row.transaction_hash for row in a], first_order)
            self.assertEqual([row.transaction_hash for row in b], second_order)
            self.assertEqual([op.operation_index for op in a[1].operations], [0, 1])
            self.assertIsNone(read_ordered_transactions(self.db, "2025-06-18", 3))

    def test_ledger_transaction_operation_and_event_associations(self):
        from ledger_order import read_ordered_transactions
        from tests.ledger.test_order import ordered_fixture
        from tests.test_event_order import diagnostic, event, v3, v4

        first_reset, other_reset = "2025-06-18", "2025-08-14"
        expected = {}

        def fixture(reset, sequence, version, reverse, marker):
            meta, envelopes, hashes = ordered_fixture(
                sequence=sequence, version=version, reverse=reverse)
            arm = getattr(meta, f"v{version}")
            normal, bump = envelopes
            normal_index = 1 if reverse else 0
            bump_index = 0 if reverse else 1
            # Reuse transaction hashes across ledgers and resets, but give
            # each ledger distinct event bytes. The processing vector, not
            # the envelope vector, identifies the parent transaction.
            arm.tx_processing[bump_index].tx_apply_processing = v3(
                [event(marker), event(marker)], [diagnostic(marker, False)])
            arm.tx_processing[normal_index].tx_apply_processing = v4(
                [[], [event(marker + 1)]], [(0, event(marker + 2))], [])
            normal_ops = normal.v1.tx.operations
            bump_ops = bump.fee_bump.tx.inner_tx.v1.tx.operations
            rows = [
                (normal.to_xdr_bytes(), normal_ops,
                 [(event(marker + 2), None), (event(marker + 1), 1)], []),
                (bump.to_xdr_bytes(), bump_ops,
                 [(event(marker), None), (event(marker), None)],
                 [diagnostic(marker, False)]),
            ]
            if reverse:
                rows.reverse()
            expected[(reset, sequence)] = (hashes, rows)
            return hashed_metadata(meta)

        first = fixture(first_reset, 2, 0, True, 10)
        second = fixture(first_reset, 3, 2, False, 20)
        other = fixture(other_reset, 2, 1, False, 30)
        ingestion.ingest(self.db, *self.batch(2, 3, [first, second], first_reset))
        ingestion.ingest(self.db, *self.batch(2, 2, [other], other_reset))
        ingestion.ingest(self.db, *self.batch(4, 4, [record(4)], first_reset))

        # Read committed data through a separate database connection.
        import psycopg
        with psycopg.connect(DSN) as reader:
            for (reset, sequence), (hashes, rows) in expected.items():
                with self.subTest(reset=reset, sequence=sequence):
                    actual = read_ordered_transactions(reader, reset, sequence)
                    self.assertEqual([tx.transaction_index for tx in actual], [0, 1])
                    self.assertEqual([tx.transaction_hash for tx in actual], hashes)
                    for tx, (envelope, operations, events, diagnostics) in zip(actual, rows):
                        self.assertEqual(tx.envelope_xdr, envelope)
                        self.assertEqual(
                            [(op.operation_index, op.operation_xdr) for op in tx.operations],
                            [(i, op.to_xdr_bytes()) for i, op in enumerate(operations)])
                        self.assertEqual(
                            [(e.event_index, e.event_xdr, e.operation_index) for e in tx.events],
                            [(i, payload, position)
                             for i, (payload, position) in enumerate(events)])
                        self.assertEqual(
                            [(e.diagnostic_index, e.diagnostic_xdr) for e in tx.diagnostics],
                            list(enumerate(diagnostics)))
            self.assertEqual(read_ordered_transactions(reader, first_reset, 4), ())
            self.assertIsNone(read_ordered_transactions(reader, other_reset, 3))
            self.assertEqual(reader.execute(
                "SELECT reset_date::text, sequence, transaction_count, operation_count, "
                "contract_event_count FROM ingested_ledgers ORDER BY reset_date, sequence"
            ).fetchall(), [
                (first_reset, 2, 2, 3, 4),
                (first_reset, 3, 2, 3, 4),
                (first_reset, 4, 0, 0, 0),
                (other_reset, 2, 2, 3, 4),
            ])

    def test_transaction_outcomes_round_trip(self):
        from stellar_sdk import xdr
        from ledger_order import read_ordered_transactions
        from tests.ledger.test_order import ordered_fixture

        codes = xdr.TransactionResultCode
        for sequence, bump_success in ((2, True), (3, False)):
            meta, envelopes, order = ordered_fixture(sequence=sequence)
            # Encode the real TransactionResult union arms. The inner hash
            # and result are retained in the fee-bump result.
            inner_code = codes.txSUCCESS if bump_success else codes.txFAILED
            outer_code = (codes.txFEE_BUMP_INNER_SUCCESS if bump_success
                          else codes.txFEE_BUMP_INNER_FAILED)
            # opINNER / BUMP_SEQUENCE / success or bad sequence.
            operation = struct.pack(">iii", 0, 11, 0 if bump_success else -1)
            inner_result = struct.pack(">qiI", 100, inner_code, 1) + operation + bytes(4)
            inner_tx = xdr.TransactionEnvelope(
                xdr.EnvelopeType.ENVELOPE_TYPE_TX, v1=envelopes[1].fee_bump.tx.inner_tx.v1)
            from ledger_order import envelope_hash
            fee_bump_result = (struct.pack(">qi", 200, outer_code)
                               + envelope_hash(inner_tx) + inner_result + bytes(4))
            # Use a normal successful result with two successful operations
            # on one ledger, and an early normal failure on the other.
            normal_code = codes.txSUCCESS if bump_success else codes.txBAD_SEQ
            normal_result = struct.pack(">qi", 200, normal_code)
            if bump_success:
                normal_result += struct.pack(">I", 2) + struct.pack(">iii", 0, 11, 0) * 2
            normal_result += bytes(4)
            for pair, payload in zip(meta.v0.tx_processing, (fee_bump_result, normal_result)):
                pair.result.result = xdr.TransactionResult.from_xdr_bytes(payload)
            self.assertEqual(ingestion.ingest(
                self.db, *self.batch(sequence, sequence, [hashed_metadata(meta)])
            )["ledger_count"], 1)
            with self.db.transaction():
                rows = read_ordered_transactions(self.db, "2025-06-18", sequence)
                self.assertEqual([row.transaction_hash for row in rows], order)
                self.assertEqual([row.result_code for row in rows], [outer_code, normal_code])
                self.assertEqual([row.successful for row in rows], [bump_success, bump_success])
                self.assertEqual([row.result_xdr for row in rows], [fee_bump_result, normal_result])
                self.assertEqual([row.transaction_index for row in rows], [0, 1])
                self.assertEqual([len(row.operations) for row in rows], [1, 2])

    def test_late_invalid_xdr_rolls_back_earlier_record(self):
        pair = self.batch(2, 3, [record(2), record(3)[:-1]])
        from unittest.mock import patch
        with patch.object(ingestion, "INSERT_CHUNK_ROWS", 1):
            with self.assertRaises(ValueError):
                ingestion.ingest(self.db, *pair)
        self.assertEqual(self.counts(), (0, 0))
        ingestion.ingest(self.db, *self.batch(2, 3, [record(2), record(3)]))
        self.assertEqual(self.counts(), (1, 2))

    def test_late_header_hash_mismatch_rolls_back_and_allows_retry(self):
        # Both variants remain canonical XDR with correct manifest digests.
        valid = record(3)
        for offset in (4, 40):
            corrupt = bytearray(valid)
            corrupt[offset] ^= 1
            with self.subTest(offset=offset):
                pair = self.batch(2, 3, [record(2), bytes(corrupt)])
                with self.assertRaisesRegex(ValueError, "ledger 3: header hash mismatch"):
                    ingestion.ingest(self.db, *pair)
                self.assertEqual(self.counts(), (0, 0))
        ingestion.ingest(self.db, *self.batch(2, 3, [record(2), valid]))
        self.assertEqual(self.counts(), (1, 2))

    def test_header_hash_verification_all_metadata_arms(self):
        from tests.ledger.test_header_hash import ENTRY, meta_record

        for version in (0, 1, 2):
            with self.subTest(version=version):
                reset = ("2025-06-18", "2025-08-14", "2025-10-01")[version]
                corrupt = bytes([ENTRY[0] ^ 1]) + ENTRY[1:]
                pair = self.batch(42, 42, [meta_record(version, corrupt)], reset)
                with self.assertRaisesRegex(ValueError, "ledger 42: header hash mismatch"):
                    ingestion.ingest(self.db, *pair)
                self.assertEqual(self.counts(), (version, version))
                pair = self.batch(42, 42, [meta_record(version, ENTRY)], reset)
                ingestion.ingest(self.db, *pair)
        self.assertEqual(self.counts(), (3, 3))

    def test_database_failure_rolls_back_batch_and_first_ledger(self):
        import psycopg
        with self.db.transaction():
            self.db.execute("ALTER TABLE ingested_ledgers ADD CONSTRAINT reject_three CHECK (sequence <> 3)")
        try:
            from unittest.mock import patch
            with patch.object(ingestion, "INSERT_CHUNK_ROWS", 1):
                with self.assertRaises(psycopg.errors.CheckViolation):
                    ingestion.ingest(self.db, *self.batch(2, 3, [record(2), record(3)]))
            self.assertEqual(self.counts(), (0, 0))
        finally:
            with self.db.transaction():
                self.db.execute("ALTER TABLE ingested_ledgers DROP CONSTRAINT reject_three")

    def test_conflicting_overlap_preserves_original_rows(self):
        ingestion.ingest(self.db, *self.batch(3, 4, [record(3), record(4)]))
        # Simulate a conflicting existing payload (not a consensus assertion).
        with self.db.transaction():
            self.db.execute("UPDATE ingested_ledgers SET close_meta = %s WHERE sequence = 3", (b"old",))
        with self.assertRaisesRegex(ValueError, "Conflicting reset-qualified ledger"):
            ingestion.ingest(self.db, *self.batch(2, 3, [record(2), record(3)]))
        self.assertEqual(self.counts(), (1, 2))
        with self.db.transaction():
            self.assertEqual(bytes(self.db.execute(
                "SELECT close_meta FROM ingested_ledgers WHERE sequence = 3").fetchone()[0]), b"old")

    def test_rejected_batches_are_quarantined_after_rollback(self):
        from unittest.mock import patch
        import hashlib

        # Keep the XDR structurally valid so ledger 2 is actually inserted
        # before ledger 3 fails its header hash check.
        corrupt = bytearray(record(3))
        corrupt[4] ^= 1
        pair = self.batch(2, 3, [record(2), bytes(corrupt)])
        original = [path.read_bytes() for path in pair]
        with patch.object(ingestion, "INSERT_CHUNK_ROWS", 1):
            for _ in range(2):
                with self.assertRaisesRegex(ValueError, "ledger 3: header hash mismatch"):
                    ingestion.ingest(self.db, *pair)
                self.assertEqual(self.counts(), (0, 0))
        root = pair[0].parent / ".ledger-quarantine"
        entries = list(root.iterdir())
        self.assertEqual(len(entries), 1)
        report = json.loads((entries[0] / "rejection.json").read_text())
        self.assertEqual(report["reason"], "malformed")
        self.assertEqual(report["artifact_sha256"], hashlib.sha256(original[0]).hexdigest())
        self.assertEqual((entries[0] / "artifact.bin").read_bytes(), original[0])
        self.assertEqual((entries[0] / "manifest.bin").read_bytes(), original[1])
        self.assertEqual([path.read_bytes() for path in pair], original)
        self.assertFalse(list(root.rglob("*.backref.json")))

        # A corrected batch remains importable. A later conflicting batch
        # cannot overwrite that committed history or its rejection evidence.
        ingestion.ingest(self.db, *self.batch(2, 3, [record(2), record(3)]))
        conflicting = self.batch(2, 3, [record(2), bytes(corrupt)])
        with self.assertRaisesRegex(ValueError, "Conflicting ingested batch identity"):
            ingestion.ingest(self.db, *conflicting)
        self.assertEqual(self.counts(), (1, 2))
        self.assertEqual(sorted(json.loads((entry / "rejection.json").read_text())["reason"]
                                for entry in root.iterdir()), ["conflict", "malformed"])
        self.assertEqual((entries[0] / "artifact.bin").read_bytes(), original[0])

    def test_invalid_manifest_quarantined_but_database_error_is_not(self):
        import psycopg

        pair = self.batch(2, 2, [record(2)])
        pair[1].write_bytes(b"not json")
        with self.assertRaises(ValueError):
            ingestion.ingest(self.db, *pair)
        root = pair[0].parent / ".ledger-quarantine"
        entry, = root.iterdir()
        self.assertEqual((entry / "manifest.bin").read_bytes(), b"not json")
        self.assertEqual(self.counts(), (0, 0))
        pair = self.batch(3, 3, [record(3)])
        with self.db.transaction():
            self.db.execute("ALTER TABLE ingested_ledgers ADD CONSTRAINT quarantine_test "
                            "CHECK (sequence <> 3)")
        try:
            with self.assertRaises(psycopg.errors.CheckViolation):
                ingestion.ingest(self.db, *pair)
            self.assertFalse((pair[0].parent / ".ledger-quarantine").exists())
            self.assertEqual(self.counts(), (0, 0))
        finally:
            with self.db.transaction():
                self.db.execute("ALTER TABLE ingested_ledgers DROP CONSTRAINT quarantine_test")

    def test_outer_transaction_rejected(self):
        with self.db.transaction():
            with self.assertRaisesRegex(ValueError, "idle connection"):
                ingestion.ingest(self.db, *self.batch(2, 3, [record(2), record(3)]))
        self.assertEqual(self.counts(), (0, 0))



class LedgerHeaderExtractionTest(unittest.TestCase):
    def test_metadata_arms_and_exact_fields(self):
        from stellar_sdk import xdr
        from ledger_headers import LedgerHeader, extract_ledger_header
        from tests.ledger.test_header_hash import DIGEST, ENTRY, HEADER, meta_record

        expected = LedgerHeader(42, DIGEST, bytes([17]) * 32, 1700000000, 23, HEADER)
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta = xdr.LedgerCloseMeta.from_xdr_bytes(meta_record(version, ENTRY))
                self.assertEqual(extract_ledger_header(meta), expected)

    def test_unsigned_boundaries_and_hash_mismatch(self):
        from hashlib import sha256
        from stellar_sdk import xdr
        from ledger_headers import extract_ledger_header
        from tests.ledger.test_header_hash import HEADER, meta_record

        # Hand-encode full uint64 time and uint32 version/sequence at their
        # protocol offsets without using the extraction implementation.
        raw = bytearray(HEADER)
        struct.pack_into(">I", raw, 0, 2**32 - 1)
        struct.pack_into(">Q", raw, 68, 2**64 - 1)
        struct.pack_into(">I", raw, 148, 2**32 - 1)
        raw = bytes(raw)
        entry = sha256(raw).digest() + raw + bytes(4)
        meta = xdr.LedgerCloseMeta.from_xdr_bytes(meta_record(2, entry))
        header = extract_ledger_header(meta)
        self.assertEqual((header.close_time, header.ledger_version, header.ledger_sequence),
                         (2**64 - 1, 2**32 - 1, 2**32 - 1))
        self.assertEqual(header.header_xdr, raw)
        meta.v2.ledger_header.hash = xdr.Hash(bytes(32))
        with self.assertRaisesRegex(ValueError, "header hash mismatch"):
            extract_ledger_header(meta)

    def test_read_rejects_mismatched_or_malformed_storage(self):
        from unittest.mock import Mock
        from ledger_headers import read_ledger_header
        from tests.ledger.test_header_hash import ENTRY, meta_record

        db = Mock()
        payload = meta_record(1, ENTRY)
        for row, sequence, error in (
            ((payload, 23), 43, "sequence"),
            ((payload, 24), 42, "protocol version"),
            ((payload + bytes(4), 23), 42, "Invalid stored"),
            ((payload[:-1], 23), 42, "Invalid stored"),
        ):
            with self.subTest(error=error):
                db.execute.return_value.fetchone.return_value = row
                with self.assertRaisesRegex(ValueError, error):
                    read_ledger_header(db, "2025-06-18", sequence)
        db.execute.return_value.fetchone.return_value = None
        self.assertIsNone(read_ledger_header(db, "2025-06-18", 42))


class SorobanIntegerTest(unittest.TestCase):
    def test_every_integer_width_and_signed_boundary(self):
        from soroban_values import decode_scval
        # XDR discriminants and widths, independent of the projection table.
        for name, tag, bits, signed in (
            ("U32", 3, 32, False), ("I32", 4, 32, True),
            ("U64", 5, 64, False), ("I64", 6, 64, True),
            ("TIMEPOINT", 7, 64, False), ("DURATION", 8, 64, False),
            ("U128", 9, 128, False), ("I128", 10, 128, True),
            ("U256", 11, 256, False), ("I256", 12, 256, True),
        ):
            maximum = (1 << (bits - int(signed))) - 1
            minimum = -(1 << (bits - 1)) if signed else 0
            numbers = {minimum, 0, 1, maximum - 1, maximum}
            if signed:
                numbers.update((-1, minimum + 1))
            if maximum > 2**53:
                numbers.update((2**53, 2**53 + 1))
            for number in numbers:
                with self.subTest(kind=name, number=number):
                    payload = struct.pack(">i", tag) + number.to_bytes(
                        bits // 8, "big", signed=signed)
                    projected = decode_scval(payload)
                    self.assertEqual(json.loads(json.dumps(projected)),
                                     {"type": "SCV_" + name, "value": str(number)})

    def test_nested_integer_map_keys_and_vector_order(self):
        from soroban_values import decode_scval
        key = struct.pack(">i", 11) + (2**256 - 1).to_bytes(32, "big")
        first = struct.pack(">i", 10) + (-2**127).to_bytes(16, "big", signed=True)
        second = struct.pack(">i", 9) + (2**128 - 1).to_bytes(16, "big")
        vector = struct.pack(">iii", 16, 1, 2) + first + second
        mapping = struct.pack(">iii", 17, 1, 1) + key + vector
        self.assertEqual(decode_scval(mapping), {
            "type": "SCV_MAP", "value": [{
                "key": {"type": "SCV_U256", "value": str(2**256 - 1)},
                "value": {"type": "SCV_VEC", "value": [
                    {"type": "SCV_I128", "value": str(-2**127)},
                    {"type": "SCV_U128", "value": str(2**128 - 1)},
                ]},
            }],
        })
        with self.assertRaises(ValueError):
            decode_scval(key + bytes(4))

    def test_event_projection_from_retained_xdr(self):
        from unittest.mock import Mock
        from soroban_values import read_contract_event_values
        topic = struct.pack(">i", 11) + (2**256 - 1).to_bytes(32, "big")
        data = struct.pack(">i", 12) + (-2**255).to_bytes(32, "big", signed=True)
        # ContractEvent: extension, optional contract ID, type, body version,
        # topic vector length, topic, and data.
        payload = struct.pack(">iiiii", 0, 0, 1, 0, 1) + topic + data
        connection = Mock()
        connection.execute.return_value.fetchone.return_value = (payload,)
        self.assertEqual(read_contract_event_values(connection, 7), {
            "topics": [{"type": "SCV_U256", "value": str(2**256 - 1)}],
            "data": {"type": "SCV_I256", "value": str(-2**255)},
        })
        connection.execute.assert_called_once_with(
            "SELECT event_xdr FROM archive_contract_events WHERE id = %s", (7,))
        connection.execute.return_value.fetchone.return_value = None
        self.assertIsNone(read_contract_event_values(connection, 8))


if __name__ == "__main__":
    unittest.main()
