"""Exercise compressed verification across representative protocol-era XDR.

These deterministic, unsigned fixtures test structure and integrity, not actual
network history, transaction execution, or protocol acceptance by Stellar Core.
The ledger protocol number and LedgerCloseMeta union arm are separate fields.
"""
import hashlib
import json
import struct
import tempfile
import unittest
from pathlib import Path

import zstandard
from stellar_sdk import xdr

from tests.ledger.test_ledger_order import envelope_hash, ordered_fixture, processing
from tests.test_event_order import diagnostic, event, v3, v4
from tests.operation.test_operation_host_functions import CALL, host_operation
from ledger_chain import BatchChain
from ledger_order import _envelopes
from ledger_header_hash import verify_xdr
from ledger_headers import extract_ledger_header
import testnet_archive as archive
import testnet_backref as backref
from verify_checkpoint import verify_checkpoint
from verify_ledger_records import verify_records

RESET = "2026-08-14"
# Representative classic, early Soroban, and parallel-execution-era records.
# This is not an exhaustive mapping of protocol versions to metadata arms.
CASES = ((19, 0, 0), (20, 1, 3), (22, 1, 3), (23, 2, 4), (25, 2, 4))


def fixture(sequence, previous, protocol, arm_version, tx_meta_version):
    meta, envelopes, _ = ordered_fixture(sequence=sequence, version=arm_version)
    arm = getattr(meta, f"v{arm_version}")
    if arm_version == 1:
        # Early Soroban generalized sets have sequential phases, not the
        # parallel phase used by the common ordering fixture.
        arm.tx_set.v1_tx_set.phases = [
            xdr.TransactionPhase(0, v0_components=[xdr.TxSetComponent(
                xdr.TxSetComponentType.TXSET_COMP_TXS_MAYBE_DISCOUNTED_FEE,
                xdr.TxSetComponentTxsMaybeDiscountedFee(None, [envelope]))])
            for envelope in envelopes
        ]
    ordinary, bump = list(_envelopes(meta, arm))
    if tx_meta_version:
        # Nonempty submitted host operation and event metadata exercise the
        # nested XDR rather than just the outer union discriminant.
        bump.fee_bump.tx.inner_tx.v1.tx.operations = [host_operation(CALL)]
        arm.total_byte_size_of_live_soroban_state = xdr.Uint64(2**32 + sequence)
    arm.tx_processing = [processing(envelope_hash(bump), arm_version),
                         processing(envelope_hash(ordinary), arm_version)]
    if tx_meta_version == 3:
        arm.tx_processing[0].tx_apply_processing = v3(
            [event(42)], [diagnostic(7, False)])
    elif tx_meta_version == 4:
        arm.tx_processing[0].tx_apply_processing = v4(
            [[event(42)]], [], [diagnostic(7, False)])

    entry = arm.ledger_header
    entry.header.ledger_version = xdr.Uint32(protocol)
    entry.header.previous_ledger_hash.hash = previous
    digest = hashlib.sha256(entry.header.to_xdr_bytes()).digest()
    entry.hash.hash = digest
    return meta.to_xdr_bytes(), digest


def batch(first, records):
    return struct.pack(">III", first, first + len(records) - 1, len(records)) + b"".join(records)


def save_batch(root, first, records):
    last = first + len(records) - 1
    artifact = root / f"{first}-{last}.xdr.zst"
    raw = batch(first, records)
    artifact.write_bytes(zstandard.ZstdCompressor().compress(raw))
    manifest = artifact.with_name(artifact.name + ".backref.json")
    manifest.write_text(json.dumps(backref.make_manifest(
        artifact, RESET, "s3://example/" + artifact.name, first, last)), encoding="utf-8")
    return artifact, manifest, raw


class ProtocolVerificationTest(unittest.TestCase):
    def test_mixed_protocol_compressed_records_and_checkpoint(self):
        records, digests = [], []
        previous = bytes(32)
        for sequence, (protocol, arm, tx_meta) in enumerate(CASES, 2):
            raw, previous = fixture(sequence, previous, protocol, arm, tx_meta)
            records.append(raw)
            digests.append(previous)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            # Split across the early/late Soroban boundary, keeping both
            # classic and Soroban metadata in the first compressed batch.
            batches = [save_batch(root, 2, records[:3]), save_batch(root, 5, records[3:])]
            chain = BatchChain()
            observed = []

            def observe(meta):
                header = extract_ledger_header(meta)
                arm = getattr(meta, f"v{meta.v}")
                tx_meta = arm.tx_processing[0].tx_apply_processing.v
                observed.append((header.ledger_version, meta.v, tx_meta))
                self.assertEqual(header.ledger_hash, digests[header.ledger_sequence - 2])
                self.assertEqual(len(arm.tx_processing), 2)
                if meta.v:
                    self.assertEqual(arm.total_byte_size_of_live_soroban_state.uint64,
                                     2**32 + header.ledger_sequence)
                    _, bump = list(_envelopes(meta, arm))
                    self.assertEqual(bump.fee_bump.tx.inner_tx.v1.tx.operations[0].to_xdr_bytes(),
                                     host_operation(CALL).to_xdr_bytes())
                    expected = (v3([event(42)], [diagnostic(7, False)]) if tx_meta == 3
                                else v4([[event(42)]], [], [diagnostic(7, False)]))
                    self.assertEqual(arm.tx_processing[0].tx_apply_processing.to_xdr_bytes(),
                                     expected.to_xdr_bytes())
                chain.add(meta)

            for first, last, (artifact, manifest, raw) in (
                    (2, 4, batches[0]), (5, 6, batches[1])):
                metadata = backref.verify(artifact, manifest)
                self.assertEqual(metadata["ledger_range"], {"first": first, "last": last})
                self.assertEqual(archive.verify_sequences(
                    artifact, first, last, len(raw), on_record=observe), len(raw))
            self.assertEqual(observed, list(CASES))
            self.assertEqual((chain.first, chain.last, chain.last_hash), (2, 6, digests[-1].hex()))
            manifests = [item[1] for item in batches]
            result = verify_checkpoint(manifests, RESET, 2, 6, digests[-1].hex())
            self.assertEqual(result["verified_header_count"], len(CASES))
            self.assertEqual(result["checkpoint_hash"], digests[-1].hex())
            with self.assertRaisesRegex(ValueError, "checkpoint hash mismatch"):
                verify_checkpoint(manifests, RESET, 2, 6, "00" * 32)

    def test_each_protocol_rejects_truncation_wrong_sequence_and_header_digest(self):
        for protocol, arm, tx_meta in CASES:
            with self.subTest(protocol=protocol, arm=arm):
                raw, digest = fixture(2, bytes(32), protocol, arm, tx_meta)
                self.assertEqual(verify_records(batch(2, [raw]), 2, 2), 1)
                self.assertEqual(verify_xdr(raw, metadata=True)["ledger_hash"], digest.hex())
                with self.assertRaises(ValueError):
                    verify_records(batch(2, [raw[:-4]]), 2, 2)
                with self.assertRaises(ValueError):
                    verify_records(batch(3, [raw]), 3, 3)
                meta = xdr.LedgerCloseMeta.from_xdr_bytes(raw)
                entry = getattr(meta, f"v{arm}").ledger_header
                entry.hash.hash = bytes([digest[0] ^ 1]) + digest[1:]
                # A canonical record with a wrong embedded hash can pass
                # sequence verification but must fail the stronger hash check.
                corrupted = meta.to_xdr_bytes()
                self.assertEqual(verify_records(batch(2, [corrupted]), 2, 2), 1)
                with self.assertRaisesRegex(ValueError, "header hash mismatch"):
                    verify_xdr(corrupted, metadata=True)

    def test_valid_individual_headers_do_not_prove_cross_protocol_link(self):
        classic, digest = fixture(2, bytes(32), *CASES[0])
        soroban, _ = fixture(3, bytes([1]) * 32, *CASES[1])
        self.assertEqual(verify_xdr(classic, metadata=True)["ledger_hash"], digest.hex())
        verify_xdr(soroban, metadata=True)
        chain = BatchChain()
        with self.assertRaisesRegex(ValueError, "previous-ledger hash mismatch"):
            verify_records(batch(2, [classic, soroban]), 2, 3, on_record=chain.add)
