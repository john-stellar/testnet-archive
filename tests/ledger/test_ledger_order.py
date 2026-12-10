"""Test recorded apply order with real synthetic Stellar XDR."""
import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

from stellar_sdk import Account, Network, StrKey, TransactionBuilder, xdr

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from ledger_order import envelope_hash, ordered_transactions, read_ordered_transactions
from tests.verify.test_verify_ledger_records import record

NETWORK = Network.TESTNET_NETWORK_PASSPHRASE


def transaction(sequence, count):
    address = StrKey.encode_ed25519_public_key(bytes([1]) * 32)
    builder = TransactionBuilder(Account(address, sequence), NETWORK, base_fee=100)
    builder.add_time_bounds(0, 0)
    for i in range(count):
        builder.append_bump_sequence_op(bump_to=100 + i)
    return builder.build()


def processing(digest, version=0):
    # Synthetic txBAD_SEQ result (no operation results), retaining all
    # submitted operations. This fixture asserts ordering, not consensus.
    raw = digest + struct.pack(">qiIIII", 0, -5, 0, 0, 0, 0)
    if version == 2:
        raw = bytes(4) + raw + bytes(4)
        return xdr.TransactionResultMetaV1.from_xdr_bytes(raw)
    return xdr.TransactionResultMeta.from_xdr_bytes(raw)


def ordered_fixture(sequence=2, version=0, reverse=True):
    first, second = transaction(10, 2), transaction(20, 1)
    address = StrKey.encode_ed25519_public_key(bytes([2]) * 32)
    bump = TransactionBuilder.build_fee_bump_transaction(address, 200, second, NETWORK)
    envelopes = [first.to_xdr_object(), bump.to_xdr_object()]
    order = [bump.hash(), first.hash()] if reverse else [first.hash(), bump.hash()]
    meta = xdr.LedgerCloseMeta.from_xdr_bytes(record(sequence))
    pairs = [processing(digest, version) for digest in order]
    if version == 0:
        meta.v0.tx_set.txs = envelopes
        meta.v0.tx_processing = pairs
        return meta, envelopes, order

    # Build the generalized set directly using the generated SDK types.
    component = xdr.TxSetComponent(
        xdr.TxSetComponentType.TXSET_COMP_TXS_MAYBE_DISCOUNTED_FEE,
        xdr.TxSetComponentTxsMaybeDiscountedFee(None, envelopes[:1]))
    sequential = xdr.TransactionPhase(0, v0_components=[component])
    parallel = xdr.TransactionPhase(1, parallel_txs_component=xdr.ParallelTxsComponent(
        None, [xdr.ParallelTxExecutionStage([xdr.DependentTxCluster(envelopes[1:])])]))
    tx_set = xdr.GeneralizedTransactionSet(1, xdr.TransactionSetV1(
        meta.v0.tx_set.previous_ledger_hash, [sequential, parallel]))
    raw = (struct.pack(">ii", version, 0) + meta.v0.ledger_header.to_xdr_bytes()
           + tx_set.to_xdr_bytes() + struct.pack(">I", len(pairs))
           + b"".join(pair.to_xdr_bytes() for pair in pairs)
           + bytes(4 + 4 + 8 + 4 + (4 if version == 1 else 0)))
    return xdr.LedgerCloseMeta.from_xdr_bytes(raw), envelopes, order


class LedgerOrderTest(unittest.TestCase):
    def test_apply_order_not_set_order_and_fee_bump_operations(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, envelopes, order = ordered_fixture(version=version)
                protocol = 22 + version
                getattr(meta, f"v{version}").ledger_header.header.ledger_version = xdr.Uint32(protocol)
                rows = ordered_transactions(meta)
                self.assertEqual([r.protocol_version for r in rows], [protocol, protocol])
                self.assertTrue(all(op.protocol_version == protocol for r in rows for op in r.operations))
                self.assertEqual([r.transaction_index for r in rows], [0, 1])
                self.assertEqual([r.transaction_hash for r in rows], order)
                self.assertEqual([r.envelope_xdr for r in rows],
                                 [e.to_xdr_bytes() for e in reversed(envelopes)])
                self.assertEqual([op.operation_index for op in rows[1].operations], [0, 1])
                self.assertEqual([op.operation_xdr for op in rows[1].operations],
                                 [op.to_xdr_bytes() for op in envelopes[0].v1.tx.operations])
                self.assertEqual([op.operation_xdr for op in rows[0].operations],
                                 [op.to_xdr_bytes() for op in
                                  envelopes[1].fee_bump.tx.inner_tx.v1.tx.operations])
                self.assertEqual([r.result_xdr for r in rows],
                                 [p.result.result.to_xdr_bytes() for p in
                                  getattr(meta, f"v{version}").tx_processing])
                self.assertEqual(ordered_transactions(
                    xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())), rows)

    def test_hashes_use_network_and_legacy_signature_payload(self):
        envelope = transaction(10, 2)
        modern = envelope.to_xdr_object()
        # Its plain ed25519 source and time bounds have identical fields
        # after removing the MuxedAccount discriminant.
        legacy = xdr.TransactionEnvelope.from_xdr_bytes(
            struct.pack(">i", 0) + modern.v1.tx.to_xdr_bytes()[4:] + bytes(4))
        self.assertEqual(envelope_hash(modern), envelope.hash())
        self.assertEqual(envelope_hash(legacy), envelope.hash())
        self.assertNotEqual(envelope_hash(modern, "another network"), envelope.hash())

    def test_reject_incomplete_or_ambiguous_pairs(self):
        for defect in ("missing", "duplicate-result", "duplicate-envelope", "extra"):
            with self.subTest(defect=defect):
                meta, envelopes, _ = ordered_fixture()
                if defect == "missing":
                    meta.v0.tx_set.txs.pop()
                elif defect == "duplicate-result":
                    meta.v0.tx_processing.append(meta.v0.tx_processing[0])
                elif defect == "duplicate-envelope":
                    meta.v0.tx_set.txs.append(envelopes[0])
                else:
                    meta.v0.tx_processing.pop()
                with self.assertRaises(ValueError):
                    ordered_transactions(meta)

    def test_reset_qualified_read_and_empty_ledger(self):
        db = Mock()
        db.execute.return_value.fetchone.return_value = (record(2), 0)
        self.assertEqual(read_ordered_transactions(db, "2025-06-18", 2), ())
        db.execute.assert_called_once_with(
            "SELECT close_meta, protocol_version FROM ingested_ledgers WHERE reset_date = %s AND sequence = %s",
            ("2025-06-18", 2))
        db.execute.return_value.fetchone.return_value = None
        self.assertIsNone(read_ordered_transactions(db, "2025-08-14", 2))
        db.execute.return_value.fetchone.return_value = (record(3), 0)
        with self.assertRaisesRegex(ValueError, "sequence"):
            read_ordered_transactions(db, "2025-06-18", 2)
