"""Guard exact monetary base units and browser-safe serialization."""
import json
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from monetary_values import base_units_string, classic_amount_string, xdr_integer


class MonetaryValuesTest(unittest.TestCase):
    def test_classic_decimal_format(self):
        cases = {
            0: "0.0000000",
            1: "0.0000001",
            -1: "-0.0000001",
            10_000_001: "1.0000001",
            9_007_199_254_740_993: "900719925.4740993",
            (1 << 63) - 1: "922337203685.4775807",
            -(1 << 63): "-922337203685.4775808",
        }
        for amount, expected in cases.items():
            with self.subTest(amount=amount):
                self.assertEqual(classic_amount_string(amount), expected)
        for amount in (1 << 63, -(1 << 63) - 1):
            with self.assertRaises(ValueError):
                classic_amount_string(amount)

    def test_no_float_or_implicit_coercion(self):
        for value in (1.0, True, "1", None):
            with self.subTest(value=value), self.assertRaises(TypeError):
                base_units_string(value)
            with self.assertRaises(TypeError):
                classic_amount_string(value)

    def test_exact_xdr_integer_and_json_round_trip(self):
        from stellar_sdk import xdr

        formats = (
            (xdr.Uint32, 4, False),
            (xdr.Uint64, 8, False),
            (xdr.Int64, 8, True),
            (xdr.Int128Parts, 16, True),
            (xdr.UInt128Parts, 16, False),
        )
        for kind, width, signed in formats:
            minimum = -(1 << (8 * width - 1)) if signed else 0
            maximum = (1 << (8 * width - int(signed))) - 1
            candidates = {minimum, maximum, 0, 1}
            if maximum > (1 << 53):
                candidates.update({(1 << 53), (1 << 53) + 1})
            for amount in candidates:
                with self.subTest(kind=kind, amount=amount):
                    payload = amount.to_bytes(width, "big", signed=signed)
                    decoded = xdr_integer(kind.from_xdr_bytes(payload))
                    self.assertIs(type(decoded), int)
                    self.assertEqual(decoded, amount)
                    encoded = json.dumps({"amount": base_units_string(decoded)})
                    self.assertEqual(json.loads(encoded)["amount"], str(amount))
                    self.assertEqual(decoded.to_bytes(width, "big", signed=signed), payload)
        for value in (1, 1.0, True, "1"):
            with self.assertRaises(TypeError):
                xdr_integer(value)

    def test_ordered_transaction_fees_are_exact(self):
        from dataclasses import replace
        from stellar_sdk import xdr
        from ledger_order import ordered_transactions
        from tests.ledger.test_ledger_order import ordered_fixture

        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, envelopes, _ = ordered_fixture(version=version)
                rows = ordered_transactions(meta)
                self.assertEqual(rows[0].fee_bid_stroops,
                                 envelopes[1].fee_bump.tx.fee.int64)
                self.assertEqual(rows[1].fee_bid_stroops,
                                 envelopes[0].v1.tx.fee.uint32)
                self.assertEqual(rows[0].fee_charged_stroops, 0)
                amount = (1 << 53) + 1
                envelope = xdr.TransactionEnvelope.from_xdr_bytes(rows[0].envelope_xdr)
                envelope.fee_bump.tx.fee = xdr.Int64(amount)
                result = xdr.TransactionResult.from_xdr_bytes(rows[0].result_xdr)
                result.fee_charged = xdr.Int64(amount + 2)
                row = replace(rows[0], envelope_xdr=envelope.to_xdr_bytes(),
                              result_xdr=result.to_xdr_bytes())
                self.assertEqual(row.fee_amounts_json(), {
                    "fee_bid_stroops": str(amount),
                    "fee_charged_stroops": str(amount + 2),
                })
                self.assertEqual(json.loads(json.dumps(row.fee_amounts_json())),
                                 row.fee_amounts_json())

    def test_payment_amount_xdr_retains_adjacent_large_values(self):
        from stellar_sdk import xdr

        for amount in ((1 << 53), (1 << 53) + 1, (1 << 63) - 1):
            with self.subTest(amount=amount):
                # A classic payment amount uses the same signed i64 XDR type.
                value = xdr.Int64.from_xdr_bytes(struct.pack(">q", amount))
                self.assertEqual(xdr_integer(value), amount)
                self.assertEqual(value.to_xdr_bytes(), struct.pack(">q", amount))
