"""Verify exact submitted transfers across ledger-close metadata variants."""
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

KEY = bytes([4]) * 32
ISSUER = bytes([5]) * 32
DEST = struct.pack(">IQ", 256, 2**64 - 1) + KEY
NATIVE = bytes(4)
CREDIT = struct.pack(">i", 1) + b"USD\x00" + bytes(4) + ISSUER


def operation(kind, payload):
    return xdr.Operation.from_xdr_bytes(struct.pack(">ii", 0, kind) + payload)


class OperationTransfersTest(unittest.TestCase):
    def test_payment_paths_and_fee_bump_preserve_signed_amounts(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                meta, _, _ = ordered_fixture(version=version)
                arm = getattr(meta, f"v{version}")
                ordinary, bump = list(_envelopes(meta, arm))
                ordinary.v1.tx.operations = [
                    operation(1, DEST + CREDIT + struct.pack(">q", 2**63 - 1)),
                    operation(2, NATIVE + struct.pack(">q", 91) + DEST + CREDIT +
                              struct.pack(">qI", 80, 1) + NATIVE),
                    operation(13, CREDIT + struct.pack(">q", 100) + DEST + NATIVE +
                              struct.pack(">qI", 90, 0)),
                ]
                bump.fee_bump.tx.inner_tx.v1.tx.operations = [
                    operation(1, DEST + NATIVE + struct.pack(">q", -1))]
                first, second = envelope_hash(ordinary), envelope_hash(bump)
                arm.tx_processing = [processing(second, version), processing(first, version)]
                meta = xdr.LedgerCloseMeta.from_xdr_bytes(meta.to_xdr_bytes())
                rows = search_index.ledger_entry(meta)["transaction_operation_transfers"]
                source = StrKey.encode_ed25519_public_key(bytes([1]) * 32)
                destination = StrKey.encode_med25519_public_key(KEY + (2**64 - 1).to_bytes(8,"big"))
                credit = {"kind":"credit", "code_hex":"55534400",
                          "issuer":StrKey.encode_ed25519_public_key(ISSUER)}
                self.assertEqual(rows[first.hex()][0], {"source":source, "destination":destination,
                    "asset":credit, "amount":str(2**63 - 1)})
                self.assertEqual(rows[first.hex()][1], {"source":source, "destination":destination,
                    "send_asset":{"kind":"native"}, "dest_asset":credit,
                    "send_amount":"91", "dest_amount":"80", "path":[{"kind":"native"}]})
                self.assertEqual(rows[first.hex()][2], {"source":source, "destination":destination,
                    "send_asset":credit, "dest_asset":{"kind":"native"},
                    "send_amount":"100", "dest_amount":"90", "path":[]})
                self.assertEqual(rows[second.hex()][0]["source"], source)
                self.assertEqual(rows[second.hex()][0]["amount"], "-1")

    def test_legacy_create_merge_and_clawback(self):
        meta, _, _ = ordered_fixture()
        modern = transaction(10, 2).to_xdr_object()
        modern.v1.tx.operations = [
            operation(0, bytes(4) + KEY + struct.pack(">q", 100)),
            operation(8, DEST),
            operation(19, CREDIT + DEST + struct.pack(">q", 200)),
        ]
        legacy = xdr.TransactionEnvelope.from_xdr_bytes(
            struct.pack(">i", 0) + modern.v1.tx.to_xdr_bytes()[4:] + bytes(4))
        digest = envelope_hash(legacy)
        meta.v0.tx_set.txs = [legacy]
        meta.v0.tx_processing = [processing(digest)]
        rows = search_index.ledger_entry(meta)["transaction_operation_transfers"][digest.hex()]
        self.assertEqual(rows[0]["asset"], {"kind":"native"})
        self.assertEqual(rows[0]["amount"], "100")
        self.assertEqual(rows[0]["destination"], StrKey.encode_ed25519_public_key(KEY))
        self.assertNotIn("amount", rows[1])
        self.assertEqual(rows[2]["amount"], "200")
        self.assertEqual(rows[2]["destination"], rows[1]["destination"])
        self.assertEqual(rows[2]["source"], StrKey.encode_ed25519_public_key(bytes([1]) * 32))
        meta.v0.tx_set.txs.append(modern)
        self.assertNotIn("transaction_operation_transfers", search_index.ledger_entry(meta))
