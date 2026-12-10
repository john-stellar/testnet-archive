"""Field-level availability must not fabricate historical values."""

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

from stellar_sdk import xdr

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from historical_fields import FieldState, HistoricalField, eviction_keys, read_eviction_keys
from tests.ledger.test_ledger_order import ordered_fixture
from tests.verify.test_verify_ledger_records import record


class HistoricalFieldTest(unittest.TestCase):
    def test_value_invariant_and_falsey_values(self):
        for value in (0, False, "", b"", (), []):
            with self.subTest(value=value):
                self.assertEqual(HistoricalField(FieldState.AVAILABLE, value).value, value)
        with self.assertRaises(ValueError):
            HistoricalField(FieldState.AVAILABLE)
        for state in (FieldState.UNAVAILABLE, FieldState.UNSUPPORTED, FieldState.NOT_APPLICABLE):
            self.assertIsNone(HistoricalField(state).value)
            with self.assertRaises(ValueError):
                HistoricalField(state, 0)
        with self.assertRaises(ValueError):
            HistoricalField("available", 1)

    def test_missing_legacy_and_empty_vector_are_distinct(self):
        self.assertEqual(eviction_keys(None), HistoricalField(FieldState.UNAVAILABLE))
        self.assertEqual(eviction_keys(xdr.LedgerCloseMeta.from_xdr_bytes(record(2))),
                         HistoricalField(FieldState.UNSUPPORTED))
        for version in (1, 2):
            with self.subTest(version=version):
                meta, _, _ = ordered_fixture(version=version)
                self.assertEqual(eviction_keys(meta), HistoricalField(FieldState.AVAILABLE, ()))

    def test_nonempty_vector_retains_exact_order_and_bytes(self):
        key = xdr.LedgerKey.from_xdr_bytes(bytes.fromhex("00000000" + "00000000" + "12" * 32))
        for version in (1, 2):
            with self.subTest(version=version):
                meta, _, _ = ordered_fixture(version=version)
                getattr(meta, f"v{version}").evicted_keys = [key, key]
                decoded = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
                self.assertEqual(eviction_keys(decoded),
                                 HistoricalField(FieldState.AVAILABLE,
                                                 (key.to_xdr_bytes(), key.to_xdr_bytes())))

    def test_reset_qualified_read_and_invalid_record(self):
        db = Mock()
        db.execute.return_value.fetchone.return_value = None
        self.assertEqual(read_eviction_keys(db, "2025-06-18", 2).state, FieldState.UNAVAILABLE)
        db.execute.assert_called_once_with(
            "SELECT close_meta FROM ingested_ledgers WHERE reset_date = %s AND sequence = %s",
            ("2025-06-18", 2))
        db.execute.return_value.fetchone.return_value = (record(2),)
        self.assertEqual(read_eviction_keys(db, "2025-08-14", 2).state, FieldState.UNSUPPORTED)
        meta, _, _ = ordered_fixture(version=2)
        db.execute.return_value.fetchone.return_value = (meta.to_xdr_bytes(),)
        self.assertEqual(read_eviction_keys(db, "2025-08-14", 2),
                         HistoricalField(FieldState.AVAILABLE, ()))
        db.execute.return_value.fetchone.return_value = (record(3),)
        with self.assertRaisesRegex(ValueError, "sequence"):
            read_eviction_keys(db, "2025-08-14", 2)
        db.execute.return_value.fetchone.return_value = (record(2) + bytes(4),)
        with self.assertRaises(ValueError):
            read_eviction_keys(db, "2025-08-14", 2)
