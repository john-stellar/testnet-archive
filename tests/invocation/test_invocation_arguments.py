"""Exercise the argument preview with real, canonical SCVal XDR."""
from hashlib import sha256
import struct
import unittest

from stellar_sdk import StrKey, xdr
from tests.operation.test_operation_host_functions import search_index  # Adds tools to sys.path
from invocation_arguments import invocation_arguments


def val(tag, payload=b""):
    return struct.pack(">I", tag) + payload


def opaque(data):
    return struct.pack(">I", len(data)) + data + bytes((-len(data)) % 4)


def project(*raw):
    return invocation_arguments([xdr.SCVal.from_xdr_bytes(item) for item in raw])


class InvocationArgumentsTest(unittest.TestCase):
    def test_ordered_nested_types_and_exact_integers(self):
        number = val(12, (-2**255).to_bytes(32, "big", signed=True))
        address = val(18, struct.pack(">I", 1) + bytes(32))
        string = val(14, opaque(b"<img>"))
        blob = val(13, opaque(b"\x00\xff"))
        mapping = val(17, struct.pack(">II", 1, 1) + val(3, bytes(4)) + string)
        vector = val(16, struct.pack(">II", 1, 2) + address + mapping)
        self.assertEqual(project(number, vector, blob, val(0, struct.pack(">I", 1)), val(1)), [
            {"type": "SCV_I256", "value": str(-2**255)},
            {"type": "SCV_VEC", "value": [
                {"type": "SCV_ADDRESS", "value": StrKey.encode_contract(bytes(32))},
                {"type": "SCV_MAP", "value": [
                    {"key": {"type": "SCV_U32", "value": "0"},
                     "value": {"type": "SCV_STRING", "hex": "3c696d673e"}}]}]},
            {"type": "SCV_BYTES", "hex": "00ff"},
            {"type": "SCV_BOOL", "value": True},
            {"type": "SCV_VOID", "value": None}])

    def test_limits_and_empty_values(self):
        large = val(13, opaque(bytes(513)))
        self.assertEqual(project(large), [{"type": "SCV_BYTES", "xdr_bytes": len(large),
                                          "sha256": sha256(large).hexdigest()}])
        self.assertEqual(len(project(*([val(1)] * 20))), 16)
        self.assertEqual(project(), [])
        self.assertEqual(project(val(16, bytes(4))), [{"type": "SCV_VEC", "value": None}])
        deep = val(16, struct.pack(">II", 1, 0))
        for _ in range(12):
            deep = val(16, struct.pack(">II", 1, 1) + deep)
        row = project(deep)[0]
        for _ in range(12):
            row = row["value"][0]
        self.assertEqual(row, {"type": "SCV_VEC", "xdr_hex": val(16, struct.pack(">II", 1, 0)).hex()})
