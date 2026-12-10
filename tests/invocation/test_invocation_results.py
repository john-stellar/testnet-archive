"""Use encoded XDR to test return attribution, including fee-bump transactions."""

import struct
import unittest
from hashlib import sha256

from stellar_sdk import xdr

from tests.test_event_order import words, vector
from tests.ledger.test_ledger_order import ordered_fixture, processing, envelope_hash
from tests.operation.test_operation_host_functions import CALL, UPLOAD, host_operation
from tests.operation.test_operation_results import payload
from tests.test_search_index import search_index
from ledger_order import _envelopes


def metadata(version, value):
    if version == 3:
        raw = words(3, 0, 0, 1, 0, 0, 1, 0, 0) + value + words(0)
    else:
        raw = (words(4, 0, 0) + vector([words(0, 0, 0)]) +
               words(0, 1, 0, int(value is not None)) + (value or b"") + words(0, 0))
    return xdr.TransactionMeta.from_xdr_bytes(raw)


def success_result():
    # InvokeHostFunctionSuccess holds a hash, not the returned SCVal.
    return words(0, 24, 0) + bytes(32)


class InvocationResultsTest(unittest.TestCase):
    def test_real_metadata_versions_fee_bump_void_large_and_missing(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, _, _ = ordered_fixture(version=version)
                arm = getattr(meta, f"v{version}")
                normal, bump = list(_envelopes(meta, arm))
                normal.v1.tx.operations = [host_operation(CALL)]
                bump.fee_bump.tx.inner_tx.v1.tx.operations = [host_operation(CALL)]
                a, b = envelope_hash(normal), envelope_hash(bump)
                inner = xdr.TransactionEnvelope(xdr.EnvelopeType.ENVELOPE_TYPE_TX,
                                                v1=bump.fee_bump.tx.inner_tx.v1)
                arm.tx_processing = [processing(b, version), processing(a, version)]
                first, second = arm.tx_processing
                first.result.result = xdr.TransactionResult.from_xdr_bytes(
                    struct.pack(">qi", 200, 1) + envelope_hash(inner) +
                    payload(0, [success_result()]) + bytes(4))
                second.result.result = xdr.TransactionResult.from_xdr_bytes(
                    payload(0, [success_result()]))
                huge = words(13, 516) + bytes(516)
                first.tx_apply_processing = metadata(4, huge)
                second.tx_apply_processing = metadata(3, words(1))
                def results():
                    decoded = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
                    return search_index.ledger_entry(decoded).get("transaction_invocation_results", {})
                self.assertEqual(results(), {
                    a.hex(): {"xdr_hex": "00000001"},
                    b.hex(): {"type": "SCV_BYTES", "xdr_bytes": len(huge),
                              "sha256": sha256(huge).hexdigest()}})
                first.tx_apply_processing = metadata(4, None)
                self.assertEqual(results(), {a.hex(): {"xdr_hex": "00000001"}})
                second.tx_apply_processing = metadata(4, words(5) + bytes.fromhex("ffffffffffffffff"))
                self.assertEqual(results()[a.hex()]["xdr_hex"], "00000005ffffffffffffffff")
                second.result.result = xdr.TransactionResult.from_xdr_bytes(payload(-1, [words(0, 24, 0xffffffff)]))
                self.assertEqual(results(), {})

    def test_no_attribution_to_upload_duplicate_or_multiple_operations(self):
        meta, _, _ = ordered_fixture()
        arm = meta.v0
        normal = arm.tx_set.txs[0]
        for operations in ([host_operation(UPLOAD)], [host_operation(CALL), host_operation(CALL)]):
            normal.v1.tx.operations = operations
            digest = envelope_hash(normal)
            row = processing(digest)
            row.result.result = xdr.TransactionResult.from_xdr_bytes(
                payload(0, [success_result()] * len(operations)))
            row.tx_apply_processing = metadata(3, words(1))
            arm.tx_processing = [row]
            self.assertNotIn("transaction_invocation_results", search_index.ledger_entry(meta))
        normal.v1.tx.operations = [host_operation(CALL)]
        digest = envelope_hash(normal)
        row = processing(digest)
        row.result.result = xdr.TransactionResult.from_xdr_bytes(payload(0, [success_result()]))
        row.tx_apply_processing = metadata(3, words(1))
        arm.tx_processing = [row, row]
        self.assertNotIn("transaction_invocation_results", search_index.ledger_entry(meta))
