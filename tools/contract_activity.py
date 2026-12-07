"""Project typed contract references from uniquely matched transaction records."""

from collections import Counter

from stellar_sdk import StrKey

from activity_associations import collect_references
from ledger_order import _envelopes, envelope_hash


def indexed_contract_activity(record, arm):
    hashes = [p.result.transaction_hash.hash for p in arm.tx_processing]
    counts = Counter(hashes)
    positions = {digest: i for i, digest in enumerate(hashes) if counts[digest] == 1}
    envelopes = {}
    for envelope in _envelopes(record, arm):
        digest = envelope_hash(envelope)
        if digest in positions:
            envelopes[digest] = None if digest in envelopes else envelope
    rows = {}
    for digest, envelope in envelopes.items():
        if envelope is None:
            continue
        refs = collect_references((envelope, arm.tx_processing[positions[digest]]))
        rows[digest.hex()] = sorted(StrKey.encode_contract(key) for key in refs.contracts)
    return rows
