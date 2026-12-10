"""Raw fallback preserves the complete serialized operation, not a guessed arm."""
import unittest
from unittest.mock import patch

from stellar_sdk import xdr

from tests.ledger.test_ledger_order import ordered_fixture, envelope_hash
from tests.test_search_index import search_index
from ledger_order import _envelopes, _operations


class RawOperationTest(unittest.TestCase):
    def test_future_catalog_gap_uses_exact_xdr_and_original_positions(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, _, _ = ordered_fixture(version=version)
                arm = getattr(meta, f"v{version}")
                envelopes = list(_envelopes(meta, arm))
                self.assertNotIn("transaction_operation_raw", search_index.ledger_entry(meta))
                # Simulate a newer SDK than the web catalog using a real decoded
                # operation whose type is intentionally absent from that catalog.
                with patch("operation_raw.KNOWN_OPERATION_CODES", frozenset(range(11))):
                    ledger = search_index.ledger_entry(meta)
                for envelope in envelopes:
                    digest = envelope_hash(envelope).hex()
                    operations = _operations(envelope)
                    self.assertEqual(ledger["transaction_operation_raw"][digest], [
                        {"type_code": int(op.body.type), "operation_xdr": op.to_xdr()}
                        for op in operations])
                    for raw, op in zip(ledger["transaction_operation_raw"][digest], operations):
                        self.assertEqual(xdr.Operation.from_xdr(raw["operation_xdr"]).to_xdr_bytes(),
                                         op.to_xdr_bytes())
                # Duplicate processing hashes must not create an ambiguous raw vector.
                arm.tx_processing.append(arm.tx_processing[0])
                with patch("operation_raw.KNOWN_OPERATION_CODES", frozenset()):
                    ledger = search_index.ledger_entry(meta)
                self.assertNotIn(arm.tx_processing[0].result.transaction_hash.hash.hex(),
                                 ledger.get("transaction_operation_raw", {}))
