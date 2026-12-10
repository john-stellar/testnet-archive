"""Regression coverage for reset-qualified, typed XDR associations."""
import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

from stellar_sdk import xdr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from activity_associations import collect_references, generate_activity, read_activity
from tests.ledger.test_ledger_order import ordered_fixture
from tests.test_event_order import v3
from tests.verify.test_verify_ledger_records import record


def words(*values):
    return struct.pack(">" + "I" * len(values), *values)


class ActivityAssociationsTest(unittest.TestCase):
    def test_typed_domains_and_deduplication(self):
        key = bytes([7]) * 32
        issuer = bytes([8]) * 32
        native = xdr.Asset.from_xdr_bytes(words(0))
        credit = xdr.Asset.from_xdr_bytes(words(1) + b"XLM\x00" + words(0) + issuer)
        lower = xdr.Asset.from_xdr_bytes(words(1) + b"xlm\x00" + words(0) + issuer)
        pool = xdr.TrustLineAsset.from_xdr_bytes(words(3) + key)
        account = xdr.SCAddress.from_xdr_bytes(words(0, 0) + key)
        contract = xdr.SCAddress.from_xdr_bytes(words(1) + key)
        muxed = xdr.MuxedAccount.from_xdr_bytes(struct.pack(">IQ", 256, 2**64 - 1) + key)
        opaque = xdr.Hash(bytes([9]) * 32)
        refs = collect_references([native, credit, lower, pool, account, contract,
                                   muxed, muxed, opaque, bytes([10]) * 32])
        self.assertEqual(refs.accounts, (key, issuer))
        self.assertEqual(refs.muxed_accounts, ((key, 2**64 - 1),))
        self.assertEqual(refs.contracts, (key,))
        self.assertEqual(refs.assets, ("credit:XLM:" + issuer.hex(),
                                      "credit:xlm:" + issuer.hex(), "native",
                                      "pool:" + key.hex()))

    def test_explicit_asset_preimage_not_arbitrary_contract(self):
        from hashlib import sha256
        from stellar_sdk import Network
        raw = words(1, 0)
        preimage = xdr.ContractIDPreimage.from_xdr_bytes(raw)
        expected = sha256(words(8) + sha256(
            Network.TESTNET_NETWORK_PASSPHRASE.encode()).digest() + raw).digest()
        refs = collect_references(preimage)
        self.assertEqual(refs.assets, ("contract:" + expected.hex(), "native"))
        self.assertEqual(refs.contracts, (expected,))
        self.assertNotEqual(collect_references(preimage, "other network").contracts,
                            refs.contracts)

    def test_apply_order_and_failed_diagnostic_references(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, _, hashes = ordered_fixture(version=version)
                arm = getattr(meta, f"v{version}")
                contract = bytes([11]) * 32
                # Diagnostic event with explicit contract ID on a failed call.
                raw = words(0, 0, 1) + contract + words(2, 0, 0, 3, 7)
                arm.tx_processing[0].tx_apply_processing = v3([], [raw])
                activity = generate_activity(xdr.LedgerCloseMeta.from_xdr_bytes(
                    meta.to_xdr_bytes()), "2025-06-18")
                self.assertEqual(activity.ledger_sequence, 2)
                self.assertEqual([row.transaction_hash for row in activity.transactions], hashes)
                first, second = activity.transactions
                self.assertEqual((first.transaction_index, second.transaction_index), (0, 1))
                self.assertEqual(first.references.accounts, (bytes([1])*32, bytes([2])*32))
                self.assertEqual(second.references.accounts, (bytes([1])*32,))
                self.assertEqual(first.references.contracts, (contract,))
                self.assertEqual(second.references.contracts, ())
                self.assertEqual(activity.references.contracts, (contract,))
                self.assertEqual(activity.references.accounts, first.references.accounts)
                self.assertNotEqual(activity, generate_activity(meta, "2025-08-14"))

    def test_stored_reset_scope_empty_missing_and_invalid(self):
        db = Mock()
        db.execute.return_value.fetchone.return_value = (record(2), 0)
        activity = read_activity(db, "2025-06-18", 2)
        self.assertEqual(activity.reset_date, "2025-06-18")
        self.assertEqual(activity.transactions, ())
        self.assertEqual(activity.references.assets, ())
        db.execute.assert_called_once_with(
            "SELECT close_meta, protocol_version FROM ingested_ledgers "
            "WHERE reset_date = %s AND sequence = %s", ("2025-06-18", 2))
        db.execute.return_value.fetchone.return_value = None
        self.assertIsNone(read_activity(db, "2025-08-14", 2))
        db.execute.return_value.fetchone.return_value = (record(3), 0)
        with self.assertRaisesRegex(ValueError, "sequence"):
            read_activity(db, "2025-06-18", 2)
        meta, _, _ = ordered_fixture()
        meta.v0.tx_set.txs.pop()
        with self.assertRaises(ValueError):
            generate_activity(meta, "2025-06-18")
