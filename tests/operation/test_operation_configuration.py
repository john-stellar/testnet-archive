"""Exercise account configuration projection with real operation XDR."""
import struct
import unittest

from stellar_sdk import StrKey, xdr
from tests.ledger.test_ledger_order import envelope_hash, ordered_fixture, processing
from ledger_order import _envelopes
from transaction_operations import indexedTransactionOperations


def operation(kind, payload):
    return xdr.Operation.from_xdr_bytes(struct.pack(">ii", 0, kind) + payload)


class OperationConfigurationTest(unittest.TestCase):
    def test_optional_fields_and_position(self):
        key = bytes([4]) * 32
        signer = struct.pack(">i", 0) + key
        # Inflation destination absent; clear flags=0, set flags absent;
        # master weight=255, thresholds absent, empty domain, signer removal.
        options = struct.pack(">IIIIIIIIIII", 0, 1, 0, 0, 1, 255, 0, 0, 0, 1, 0)
        options += struct.pack(">I", 1) + signer + struct.pack(">I", 0)
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, _, _ = ordered_fixture(version=version)
                arm = getattr(meta, f"v{version}")
                ordinary, bump = list(_envelopes(meta, arm))
                ordinary.v1.tx.operations = [
                    operation(5, options),
                    operation(10, struct.pack(">I", 1) + b"k" + bytes(3) + struct.pack(">II", 1, 0)),
                    operation(10, struct.pack(">I", 1) + b"k" + bytes(3) + bytes(4)),
                    operation(11, struct.pack(">q", 2**63 - 1)),
                    operation(0, bytes(4) + key + struct.pack(">q", 100)),
                ]
                first, second = envelope_hash(ordinary), envelope_hash(bump)
                arm.tx_processing = [processing(second, version), processing(first, version)]
                meta = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
                rows = indexedTransactionOperations(meta, getattr(meta, f"v{version}"))[
                    "transaction_operation_configuration"][first.hex()]
                source = StrKey.encode_ed25519_public_key(bytes([1]) * 32)
                self.assertEqual(rows, [
                    {"source": source, "clear_flags": 0, "master_weight": 255,
                     "home_domain_hex": "", "signer": {"key_xdr": signer.hex(), "weight": 0}},
                    {"source": source, "name_hex": "6b", "value_hex": ""},
                    {"source": source, "name_hex": "6b", "value_hex": None},
                    {"source": source, "bump_to": str(2**63 - 1)},
                    None,
                ])
