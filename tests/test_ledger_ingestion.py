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


class SorobanIntegerTest(unittest.TestCase):
    def test_every_integer_width_and_signed_boundary(self):
        from soroban_values import decode_scval
        # XDR discriminants and widths, independent of the projection table.
        for name, tag, bits, signed in (
            ("U32", 4, 32, False), ("I32", 5, 32, True),
            ("U64", 6, 64, False), ("I64", 7, 64, True),
            ("TIMEPOINT", 8, 64, False), ("DURATION", 9, 64, False),
            ("U128", 10, 128, False), ("I128", 11, 128, True),
            ("U256", 12, 256, False), ("I256", 13, 256, True),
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
        key = struct.pack(">i", 12) + (2**256 - 1).to_bytes(32, "big")
        first = struct.pack(">i", 11) + (-2**127).to_bytes(16, "big", signed=True)
        second = struct.pack(">i", 10) + (2**128 - 1).to_bytes(16, "big")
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
            decode_scval(key + b"\\x00" * 4)

    def test_event_projection_from_retained_xdr(self):
        from unittest.mock import Mock
        from soroban_values import read_contract_event_values
        topic = struct.pack(">i", 12) + (2**256 - 1).to_bytes(32, "big")
        data = struct.pack(">i", 13) + (-2**255).to_bytes(32, "big", signed=True)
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
