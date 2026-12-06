"""Integration tests for the PostgreSQL batch transaction boundary."""

import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest

import zstandard

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ledger_ingestion as ingestion
import testnet_backref as backref
from test_verify_ledger_records import record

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
            self.db.execute("TRUNCATE ingested_batches, ingested_ledgers")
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

    def test_protocol_versions_across_resets_and_upgrades(self):
        from stellar_sdk import xdr
        from test_ledger_order import ordered_fixture
        from ledger_order import read_ordered_transactions

        def payload(sequence, protocol, version):
            meta, _, _ = ordered_fixture(sequence=sequence, version=version)
            getattr(meta, f"v{version}").ledger_header.header.ledger_version = xdr.Uint32(protocol)
            return meta.to_xdr_bytes()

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
        from test_ledger_order import ordered_fixture
        first, _, first_order = ordered_fixture(reverse=True)
        second, _, second_order = ordered_fixture(reverse=False)
        for reset, meta in (("2025-06-18", first), ("2025-08-14", second)):
            ingestion.ingest(self.db, *self.batch(2, 2, [meta.to_xdr_bytes()], reset))
        with self.db.transaction():
            a = read_ordered_transactions(self.db, "2025-06-18", 2)
            b = read_ordered_transactions(self.db, "2025-08-14", 2)
            self.assertEqual([row.transaction_hash for row in a], first_order)
            self.assertEqual([row.transaction_hash for row in b], second_order)
            self.assertEqual([op.operation_index for op in a[1].operations], [0, 1])
            self.assertIsNone(read_ordered_transactions(self.db, "2025-06-18", 3))

    def test_transaction_outcomes_round_trip(self):
        from stellar_sdk import xdr
        from ledger_order import read_ordered_transactions
        from test_ledger_order import ordered_fixture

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
                self.db, *self.batch(sequence, sequence, [meta.to_xdr_bytes()])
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
        with self.assertRaises(ValueError):
            ingestion.ingest(self.db, *pair)
        self.assertEqual(self.counts(), (0, 0))
        ingestion.ingest(self.db, *self.batch(2, 3, [record(2), record(3)]))
        self.assertEqual(self.counts(), (1, 2))

    def test_database_failure_rolls_back_batch_and_first_ledger(self):
        import psycopg
        with self.db.transaction():
            self.db.execute("ALTER TABLE ingested_ledgers ADD CONSTRAINT reject_three CHECK (sequence <> 3)")
        try:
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

    def test_outer_transaction_rejected(self):
        with self.db.transaction():
            with self.assertRaisesRegex(ValueError, "idle connection"):
                ingestion.ingest(self.db, *self.batch(2, 3, [record(2), record(3)]))
        self.assertEqual(self.counts(), (0, 0))


if __name__ == "__main__":
    unittest.main()
