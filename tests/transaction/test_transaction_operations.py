"""Exercise original operation vectors in the search-index projection."""
import importlib.util
import struct
import unittest
from pathlib import Path

from stellar_sdk import xdr

from tests.ledger.test_ledger_order import envelope_hash, ordered_fixture, processing, transaction
from ledger_order import _envelopes

spec = importlib.util.spec_from_file_location("search_index", Path(__file__).resolve().parents[2] / "tools/search-index.py")
search_index = importlib.util.module_from_spec(spec)
spec.loader.exec_module(search_index)


class TransactionOperationsTest(unittest.TestCase):
    def test_all_metadata_arms_preserve_failed_and_fee_bump_operations(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, _, order = ordered_fixture(version=version)
                arm = getattr(meta, f"v{version}")
                envelopes = list(_envelopes(meta, arm))
                # Change the first envelope to a non-alphabetical vector with repeats.
                tx = envelopes[0].v1.tx
                bump = tx.operations[0]
                # Operation: no source account, INFLATION (type 9), no payload.
                inflation = xdr.Operation.from_xdr_bytes(struct.pack(">ii", 0, 9))
                tx.operations = [bump, inflation, bump]
                arm.tx_processing[1] = processing(envelope_hash(envelopes[0]), version)
                # Round trip through XDR so the generalized and parallel arms are tested.
                meta = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
                self.assertEqual(search_index.ledger_entry(meta)["transaction_operations"], {
                    order[0].hex(): ["BUMP_SEQUENCE"],
                    envelope_hash(envelopes[0]).hex(): ["BUMP_SEQUENCE", "INFLATION", "BUMP_SEQUENCE"],
                })

    def test_legacy_empty_missing_and_ambiguous_vectors(self):
        meta, _, _ = ordered_fixture()
        modern = transaction(10, 2).to_xdr_object()
        legacy = xdr.TransactionEnvelope.from_xdr_bytes(
            struct.pack(">i", 0) + modern.v1.tx.to_xdr_bytes()[4:] + bytes(4))
        meta.v0.tx_set.txs = [legacy]
        digest = envelope_hash(legacy)
        meta.v0.tx_processing = [processing(digest)]
        self.assertEqual(search_index.ledger_entry(meta)["transaction_operations"],
                         {digest.hex(): ["BUMP_SEQUENCE", "BUMP_SEQUENCE"]})
        legacy.v0.tx.operations = []
        digest = envelope_hash(legacy)
        meta.v0.tx_processing = [processing(digest)]
        self.assertEqual(search_index.ledger_entry(meta)["transaction_operations"], {digest.hex(): []})
        meta.v0.tx_processing.append(processing(digest))
        self.assertNotIn("transaction_operations", search_index.ledger_entry(meta))
        meta.v0.tx_processing.pop()
        meta.v0.tx_set.txs.append(legacy)
        self.assertNotIn("transaction_operations", search_index.ledger_entry(meta))
        meta.v0.tx_set.txs = []
        self.assertNotIn("transaction_operations", search_index.ledger_entry(meta))
