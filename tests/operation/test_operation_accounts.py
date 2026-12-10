"""Test submitted operation account associations, including inherited sources."""
import importlib.util
import struct
import unittest
from pathlib import Path

from stellar_sdk import StrKey, xdr
from tests.ledger.test_ledger_order import envelope_hash, ordered_fixture, processing, transaction
from ledger_order import _envelopes

spec = importlib.util.spec_from_file_location("search_index", Path(__file__).resolve().parents[2] / "tools/search-index.py")
search_index = importlib.util.module_from_spec(spec)
spec.loader.exec_module(search_index)


class OperationAccountsTest(unittest.TestCase):
    def test_operation_specific_sources_and_fee_bumps(self):
        inherited = StrKey.encode_ed25519_public_key(bytes([1]) * 32)
        sponsor = StrKey.encode_ed25519_public_key(bytes([2]) * 32)
        override_key = bytes([3]) * 32
        override = StrKey.encode_ed25519_public_key(override_key)
        muxed = StrKey.encode_med25519_public_key(override_key + (2**64 - 1).to_bytes(8, "big"))
        destination_key = bytes([4]) * 32
        destination = StrKey.encode_ed25519_public_key(destination_key)
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, _, order = ordered_fixture(version=version)
                arm = getattr(meta, f"v{version}")
                envelopes = list(_envelopes(meta, arm))
                # PAYMENT to a distinct account, native asset, 1 stroop.
                payment = xdr.Operation.from_xdr_bytes(
                    struct.pack(">ii", 0, 1) + bytes(4) + destination_key + struct.pack(">iq", 0, 1))
                payment.source_account = xdr.MuxedAccount.from_xdr_bytes(
                    struct.pack(">IQ", 256, 2**64 - 1) + override_key)
                envelopes[0].v1.tx.operations[1] = payment
                digest = envelope_hash(envelopes[0])
                arm.tx_processing[1] = processing(digest, version)
                meta = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
                rows = search_index.ledger_entry(meta)["transaction_operation_accounts"]
                self.assertEqual(rows[digest.hex()], [[inherited], sorted([override, muxed, destination])])
                self.assertEqual(rows[order[0].hex()], [[inherited]])
                self.assertNotIn(sponsor, rows[order[0].hex()][0])

    def test_v0_inherits_source_and_ambiguous_hash_is_omitted(self):
        meta, _, _ = ordered_fixture()
        modern = transaction(10, 2).to_xdr_object()
        legacy = xdr.TransactionEnvelope.from_xdr_bytes(
            struct.pack(">i", 0) + modern.v1.tx.to_xdr_bytes()[4:] + bytes(4))
        digest = envelope_hash(legacy)
        meta.v0.tx_set.txs = [legacy]
        meta.v0.tx_processing = [processing(digest)]
        account = StrKey.encode_ed25519_public_key(bytes([1]) * 32)
        self.assertEqual(search_index.ledger_entry(meta)["transaction_operation_accounts"],
                         {digest.hex(): [[account], [account]]})
        meta.v0.tx_set.txs.append(modern)
        self.assertNotIn("transaction_operation_accounts", search_index.ledger_entry(meta))
