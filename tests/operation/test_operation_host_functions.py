"""Verify the four submitted Soroban host-function arms in real XDR."""

from hashlib import sha256
import struct
import unittest

from stellar_sdk import Network, StrKey, xdr
from tests.ledger.test_ledger_order import envelope_hash, ordered_fixture, processing
from tests.operation.test_operation_transfers import operation, search_index
from ledger_order import _envelopes

CONTRACT = bytes([9]) * 32
WASM_HASH = bytes([8]) * 32
SALT = bytes([7]) * 32
ADDRESS = struct.pack(">i", 1) + CONTRACT
PREIMAGE = struct.pack(">i", 0) + ADDRESS + SALT
EXECUTABLE = struct.pack(">i", 0) + WASM_HASH
SCVAL = struct.pack(">iQ", 5, 2**64 - 1)  # SCV_U64
CALL = struct.pack(">i", 0) + ADDRESS + struct.pack(">I", 4) + b"mint" + struct.pack(">I", 1) + SCVAL
UPLOAD = struct.pack(">iI", 2, 3) + b"abc" + bytes(1)
CREATE = struct.pack(">i", 1) + PREIMAGE + EXECUTABLE
CREATE_V2 = struct.pack(">i", 3) + PREIMAGE + EXECUTABLE + struct.pack(">I", 1) + SCVAL
SAC = struct.pack(">iiii", 1, 1, 0, 1)


def host_operation(host):
    return operation(24, host + bytes(4))  # Empty authorization vector


class OperationHostFunctionsTest(unittest.TestCase):
    def test_all_arms_and_fee_bump(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, _, _ = ordered_fixture(version=version)
                arm = getattr(meta, f"v{version}")
                ordinary, bump = list(_envelopes(meta, arm))
                ordinary.v1.tx.operations = [
                    host_operation(CALL), operation(11, struct.pack(">q", 100)),
                    host_operation(UPLOAD), host_operation(CREATE),
                    host_operation(CREATE_V2), host_operation(SAC)]
                override = bytes([3]) * 32
                bump.fee_bump.tx.inner_tx.v1.tx.operations = [xdr.Operation.from_xdr_bytes(
                    struct.pack(">ii", 1, 0) + override + struct.pack(">i", 24) + CALL + bytes(4))]
                first, second = envelope_hash(ordinary), envelope_hash(bump)
                arm.tx_processing = [processing(second, version), processing(first, version)]
                decoded = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
                rows = search_index.ledger_entry(decoded)["transaction_operation_host_functions"]
                call, other, upload, create, create_v2, sac = rows[first.hex()]
                source = StrKey.encode_ed25519_public_key(bytes([1]) * 32)
                self.assertEqual(call, {"source": source, "kind": "HOST_FUNCTION_TYPE_INVOKE_CONTRACT",
                    "authorization_count": 0, "target": StrKey.encode_contract(CONTRACT),
                    "target_type": "SC_ADDRESS_TYPE_CONTRACT", "function_hex": "6d696e74",
                    "argument_count": 1, "arguments": [{"type": "SCV_U64", "value": str(2**64 - 1)}]})
                self.assertIsNone(other)
                self.assertEqual(upload["wasm_sha256"], sha256(b"abc").hexdigest())
                self.assertEqual(upload["wasm_bytes"], 3)
                expected = StrKey.encode_contract(sha256(
                    struct.pack(">i", 8) + sha256(Network.TESTNET_NETWORK_PASSPHRASE.encode()).digest()
                    + PREIMAGE).digest())
                self.assertEqual(create["derived_contract"], expected)
                self.assertEqual(create["salt"], SALT.hex())
                self.assertEqual(create["wasm_sha256"], WASM_HASH.hex())
                self.assertEqual(create["constructor_argument_count"], 0)
                self.assertEqual(create_v2["derived_contract"], expected)
                self.assertEqual(create_v2["constructor_argument_count"], 1)
                self.assertEqual(sac["asset"], {"kind": "native"})
                self.assertEqual(sac["executable_type"], "CONTRACT_EXECUTABLE_STELLAR_ASSET")
                self.assertNotIn("wasm_sha256", sac)
                self.assertEqual(rows[second.hex()], [
                    {**call, "source": StrKey.encode_ed25519_public_key(override)}])
