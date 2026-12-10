"""Exercise authorization credentials and tree coordinates with serialized XDR."""

import struct
import unittest

from stellar_sdk import StrKey, xdr

from tests.test_event_order import words, vector
from tests.ledger.test_ledger_order import ordered_fixture, envelope_hash, processing
from tests.operation.test_operation_host_functions import CALL, ADDRESS, CONTRACT
from tests.operation.test_operation_transfers import operation, search_index
from ledger_order import _envelopes


def invocation(children=()):
    # AuthorizedFunction CONTRACT_FN uses the same InvokeContractArgs as CALL.
    return CALL + vector(children)


def authorization_operation(entries):
    return operation(24, CALL + vector(entries))


class ContractAuthorizationTest(unittest.TestCase):
    def test_source_address_and_nested_calls_across_ledger_arms(self):
        source = words(0) + invocation([invocation(), invocation([invocation()])])
        # Address credentials: contract address, signed int64 nonce, ledger, SCV_VOID.
        address = words(1) + ADDRESS + struct.pack(">q", -(2**63)) + words(12345, 1) + invocation()
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, _, _ = ordered_fixture(version=version)
                arm = getattr(meta, f"v{version}")
                ordinary, bump = list(_envelopes(meta, arm))
                ordinary.v1.tx.operations = [authorization_operation([source,address]),
                                              operation(11, struct.pack(">q", 100))]
                bump.fee_bump.tx.inner_tx.v1.tx.operations = [authorization_operation([address])]
                a, b = envelope_hash(ordinary), envelope_hash(bump)
                arm.tx_processing = [processing(b,version), processing(a,version)]
                decoded = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
                rows = search_index.ledger_entry(decoded)["transaction_operation_authorizations"]
                first, second = rows[a.hex()][0]
                self.assertIsNone(rows[a.hex()][1])
                self.assertEqual(first["credentials"], "SOROBAN_CREDENTIALS_SOURCE_ACCOUNT")
                self.assertEqual([n["parent"] for n in first["invocations"]], [None,0,0,2])
                self.assertEqual([n["child_count"] for n in first["invocations"]], [2,0,1,0])
                self.assertEqual(first["invocations"][0]["function_hex"], "6d696e74")
                self.assertEqual(second["authorizer"]["address"], StrKey.encode_contract(CONTRACT))
                self.assertEqual(second["nonce"], str(-(2**63)))
                self.assertEqual(second["expiration_ledger"], 12345)
                self.assertEqual(second["signature_type"], "SCV_VOID")
                self.assertEqual(rows[b.hex()], [[second]])

    def test_bounded_preview_and_ambiguous_hash(self):
        meta, _, _ = ordered_fixture()
        arm = meta.v0
        normal = arm.tx_set.txs[0]
        entry = words(0) + invocation([invocation()] * 20)
        normal.v1.tx.operations = [authorization_operation([entry] * 10)]
        digest = envelope_hash(normal)
        row = processing(digest)
        arm.tx_processing = [row]
        ledger = search_index.ledger_entry(meta)
        entries = ledger["transaction_operation_authorizations"][digest.hex()][0]
        self.assertEqual(len(entries), 8)
        self.assertEqual(len(entries[0]["invocations"]), 16)
        self.assertEqual(entries[0]["invocations"][0]["child_count"], 20)
        arm.tx_processing = [row,row]
        self.assertNotIn("transaction_operation_authorizations", search_index.ledger_entry(meta))
