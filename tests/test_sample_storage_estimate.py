"""Network-free tests for representative decoded and database storage estimates."""
import runpy
import struct
import sys
import tempfile
import unittest
from pathlib import Path

import zstandard
from stellar_sdk import xdr

from tests.verify.test_verify_ledger_records import batch as xdr_batch, record

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
estimator = runpy.run_path(str(TOOLS / "estimate/estimate-storage.py"))


class SampleStorageTest(unittest.TestCase):
    def test_strata_and_per_reset_extrapolation(self):
        def obj(seq, size):
            return {"key": str(seq), "first": seq, "last": seq, "size_bytes": size}

        inventory = {
            "2026-01-01": [obj(5, 10), obj(2, 1), obj(4, 20), obj(3, 3)],
            "2026-04-01": [obj(2, 7)],
            "2026-07-01": [],
        }
        def reader(reset, token, limit, *, attempts):
            rows = ([{"reset_date": date} for date in inventory] if reset is None
                    else inventory[reset])
            return {"entries": rows, "next_token": None}

        def sampler(reset, row, *, attempts):
            size = row["size_bytes"]
            multiplier = 2 if reset == "2026-01-01" else 5
            return {"compressed_bytes": size, "decoded_bytes": size * multiplier,
                    "database_bytes": size * multiplier + 1,
                    "transaction_count": multiplier, "event_count": 0 if size == 7 else 1}

        report = estimator["estimate"](reader, sample_reader=sampler, samples_per_reset=2)
        first, second, empty = report["resets"]
        self.assertEqual([row["key"] for row in first["samples"]], ["3", "4"])
        self.assertEqual(first["estimated_decoded_bytes"], 68)
        self.assertEqual(first["estimated_database_bytes"], 72)
        self.assertEqual(second["estimated_decoded_bytes"], 35)
        self.assertEqual(empty["samples"], [])
        self.assertEqual(report["estimated_total_decoded_bytes"], 103)
        self.assertEqual(report["estimated_total_database_bytes"], 108)
        self.assertEqual([row["estimated_transaction_count"] for row in first["samples"]], [3, 3])
        self.assertEqual(first["estimated_transaction_count"], 6)
        self.assertEqual(first["estimated_event_count"], 4)
        self.assertEqual(second["estimated_event_count"], 0)
        self.assertEqual(empty["estimated_transaction_count"], 0)
        self.assertEqual(empty["estimated_event_count"], 0)
        self.assertEqual(report["estimated_total_transaction_count"], 11)
        self.assertEqual(report["estimated_total_event_count"], 4)

    def test_sample_failure_or_size_change_is_not_a_partial_estimate(self):
        row = {"key": "batch", "first": 2, "last": 3, "size_bytes": 10}
        def mismatch(reset, batch, *, attempts):
            return {"compressed_bytes": 9, "decoded_bytes": 100, "database_bytes": 100}
        with self.assertRaisesRegex(ValueError, "differs from listing"):
            estimator["sample_estimate"]("2026-01-01", [row], mismatch, 3, 2)
        with self.assertRaisesRegex(ValueError, "compressed limit"):
            estimator["measure_sample"]("2026-01-01", row, attempts=1,
                                        max_compressed_bytes=9, max_decoded_bytes=100)

    def test_real_xdr_and_sqlite_measurement(self):
        raw = xdr_batch(record(2), record(3), record(4))
        with tempfile.TemporaryDirectory() as folder:
            artifact = Path(folder) / "sample.zst"
            database = Path(folder) / "sample.sqlite"
            artifact.write_bytes(zstandard.ZstdCompressor().compress(raw))
            result = estimator["measure_database"](artifact, "2026-01-01", 2, 4,
                                                    len(raw), database)
            self.assertEqual(result["decoded_bytes"], len(raw))
            self.assertEqual(result["ledger_count"], 3)
            self.assertEqual(result["transaction_count"], 0)
            self.assertEqual(result["event_count"], 0)
            self.assertEqual(result["database_bytes"], database.stat().st_size)
            self.assertGreater(result["database_bytes"], 0)
            with self.assertRaisesRegex(ValueError, "decoded data exceeds limit"):
                estimator["measure_database"](artifact, "2026-01-01", 2, 4,
                                              len(raw) - 1, Path(folder) / "limited.sqlite")

    def test_selected_range_samples_only_intersecting_objects(self):
        rows = [{"key": str(seq), "first": seq, "last": seq + 1, "size_bytes": 10}
                for seq in (2, 4, 6, 8)]
        def reader(reset, token, limit, *, attempts):
            return {"entries": rows if reset else [{"reset_date": "2026-01-01"}],
                    "next_token": None}
        selected = []
        def sampler(reset, batch, *, attempts):
            selected.append(batch["key"])
            return {"compressed_bytes": 10, "decoded_bytes": 20, "database_bytes": 30,
                    "transaction_count": 3, "event_count": 5}
        report = estimator["estimate"](reader, reset="2026-01-01", first=5, last=6,
                                       sample_reader=sampler)
        self.assertEqual(selected, ["4", "6"])
        self.assertEqual(report["estimated_total_decoded_bytes"], 40)
        self.assertEqual(report["estimated_total_database_bytes"], 60)
        self.assertEqual(report["estimated_total_transaction_count"], 6)
        self.assertEqual(report["estimated_total_event_count"], 10)
        self.assertEqual(report["resets"][0]["listed_ledger_count"], 2)

    def test_invalid_counts_fail_instead_of_reporting_partial_estimate(self):
        row = {"key": "batch", "first": 2, "last": 3, "size_bytes": 10}
        for field in ("transaction_count", "event_count"):
            for bad in (None, -1, True, 1.5, "1"):
                with self.subTest(field=field, bad=bad):
                    def sampler(reset, batch, *, attempts):
                        result = {"compressed_bytes": 10, "decoded_bytes": 20,
                                  "database_bytes": 30, "transaction_count": 1,
                                  "event_count": 0}
                        result[field] = bad
                        return result
                    with self.assertRaisesRegex(ValueError, "invalid measured sample count"):
                        estimator["sample_estimate"]("2026-01-01", [row], sampler, 1, 1)

    def test_nonempty_xdr_events_and_transactions(self):
        def ints(*values):
            return struct.pack(">" + "I" * len(values), *values)

        # ContractEvent with no contract ID, empty topics, and SCV_VOID data.
        event = ints(0, 0, 1, 0, 0, 1)
        diagnostic = ints(1, 1) + event  # vector length, successful call
        # TransactionMeta v3: legacy Soroban events and diagnostic events.
        v3 = ints(3, 0, 0, 0, 0, 1, 0, 2) + event * 2 + ints(1) + diagnostic
        # TransactionMeta v4: operation events and a transaction-level event.
        v4 = (ints(4, 0, 0, 1, 0, 0, 2) + event * 2
              + ints(0, 0, 1, 0) + event + diagnostic)
        # The verifier checks canonical XDR and sequence, not consensus validity.
        def ledger(seq, metas):
            close = xdr.LedgerCloseMeta.from_xdr_bytes(record(seq))
            for index, meta in enumerate(metas):
                # Hash, feeCharged, txSUCCESS, empty results, result ext,
                # empty feeProcessing, followed by transaction metadata.
                prefix = bytes([index + 1]) * 32 + bytes(8) + ints(0, 0, 0, 0)
                close.v0.tx_processing.append(xdr.TransactionResultMeta.from_xdr_bytes(prefix + meta))
            return close.to_xdr_bytes()

        raw = xdr_batch(ledger(2, [ints(0, 0), v3]), ledger(3, [v4]), record(4))
        with tempfile.TemporaryDirectory() as folder:
            artifact = Path(folder) / "sample.zst"
            artifact.write_bytes(zstandard.ZstdCompressor().compress(raw))
            result = estimator["measure_database"](artifact, "2026-01-01", 2, 4,
                                                    len(raw), Path(folder) / "sample.sqlite")
            self.assertEqual(result["transaction_count"], 3)
            self.assertEqual(result["event_count"], 5)
