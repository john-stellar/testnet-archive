"""Test exact XDR projection through the search-index exporter."""
import base64
import importlib.util
import struct
import unittest
from pathlib import Path

from stellar_sdk import xdr

from tests.ledger.test_ledger_order import envelope_hash, ordered_fixture, processing, transaction

spec = importlib.util.spec_from_file_location("search_index", Path(__file__).resolve().parents[2] / "tools/search-index.py")
search_index = importlib.util.module_from_spec(spec)
spec.loader.exec_module(search_index)


class TransactionXdrTest(unittest.TestCase):
    def test_exact_xdr_in_all_close_meta_arms_including_failed_fee_bump(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, envelopes, order = ordered_fixture(version=version)
                meta = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
                arm = getattr(meta, f"v{version}")
                rows = search_index.ledger_entry(meta)["transaction_xdr"]
                self.assertEqual(set(rows), {digest.hex() for digest in order})
                for envelope, p in zip(reversed(envelopes), arm.tx_processing):
                    row = rows[p.result.transaction_hash.hash.hex()]
                    for field, expected in (
                        ("envelope_xdr", envelope),
                        ("result_xdr", p.result.result),
                        ("metadata_xdr", p.tx_apply_processing),
                    ):
                        self.assertEqual(base64.b64decode(row[field], validate=True),
                                         expected.to_xdr_bytes())

    def test_legacy_envelope_and_ambiguous_or_missing_matches(self):
        meta, _, _ = ordered_fixture()
        modern = transaction(10, 2).to_xdr_object()
        legacy = xdr.TransactionEnvelope.from_xdr_bytes(
            struct.pack(">i", 0) + modern.v1.tx.to_xdr_bytes()[4:] + bytes(4))
        digest = envelope_hash(legacy)
        meta.v0.tx_set.txs = [legacy]
        meta.v0.tx_processing = [processing(digest)]
        row = search_index.ledger_entry(meta)["transaction_xdr"][digest.hex()]
        self.assertEqual(row["envelope_xdr"], legacy.to_xdr())
        for envelopes in ([legacy, modern], []):
            meta.v0.tx_set.txs = envelopes
            missing = search_index.ledger_entry(meta)["transaction_xdr"][digest.hex()]
            self.assertEqual(missing, {**row, "envelope_xdr": None})
        meta.v0.tx_processing.append(processing(digest))
        self.assertNotIn("transaction_xdr", search_index.ledger_entry(meta))
