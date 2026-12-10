"""Exercise Soroban resource extraction through actual XDR union arms."""

import unittest

from stellar_sdk import xdr

from tests.ledger.test_ledger_header_hash import ENTRY, meta_record
from tests.test_search_index import search_index


class LedgerSorobanResourcesTest(unittest.TestCase):
    def test_classic_metadata_has_no_soroban_resources(self):
        record = xdr.LedgerCloseMeta.from_xdr_bytes(meta_record(0, ENTRY))
        self.assertEqual(search_index.ledger_entry(record)["soroban_resources"],
                         {"state": "unsupported"})

    def test_soroban_metadata_preserves_uint64_and_eviction_count(self):
        for version in (1, 2):
            for size, count in ((0, 0), (2**64 - 1, 1)):
                with self.subTest(version=version, size=size):
                    record = xdr.LedgerCloseMeta.from_xdr_bytes(meta_record(version, ENTRY))
                    arm = getattr(record, f"v{version}")
                    arm.total_byte_size_of_live_soroban_state = xdr.Uint64(size)
                    if count:
                        # LEDGER_KEY type TTL (9), followed by a 32-byte key hash.
                        arm.evicted_keys.append(xdr.LedgerKey.from_xdr_bytes(
                            bytes.fromhex("00000009") + bytes(32)))
                    decoded = xdr.LedgerCloseMeta.from_xdr_bytes(record.to_xdr_bytes())
                    self.assertEqual(search_index.ledger_entry(decoded)["soroban_resources"], {
                        "state": "available",
                        "live_state_bytes": str(size),
                        "evicted_key_count": count,
                    })
