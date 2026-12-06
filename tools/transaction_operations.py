"""Project submitted operation types in original envelope order."""

from collections import Counter

from ledger_order import _envelopes, _operations, envelope_hash


def indexed_transaction_operations(record, arm):
    """Keep repeated operation types; omit missing or ambiguous transactions."""
    counts = Counter(p.result.transaction_hash.hash for p in arm.tx_processing)
    matches = {}
    for envelope in _envelopes(record, arm):
        digest = envelope_hash(envelope)
        if counts[digest] != 1:
            continue
        if digest in matches:
            matches[digest] = None
        else:
            matches[digest] = [op.body.type.name for op in _operations(envelope)]
    details = {digest.hex(): operations for digest, operations in matches.items()
               if operations is not None}
    return {"transaction_operations": details} if details else {}
