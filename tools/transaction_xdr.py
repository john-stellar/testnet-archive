"""Retain canonical transaction XDR in reset-qualified search observations."""

from collections import Counter

from ledger_order import _envelopes, envelope_hash


def indexed_transaction_xdr(record, arm):
    """Match submitted envelopes by hash, never by transaction-set position."""
    counts = Counter(p.result.transaction_hash.hash for p in arm.tx_processing)
    envelopes = {}
    for envelope in _envelopes(record, arm):
        digest = envelope_hash(envelope)
        if counts[digest] == 1:
            envelopes[digest] = None if digest in envelopes else envelope

    details = {}
    for processing in arm.tx_processing:
        digest = processing.result.transaction_hash.hash
        if counts[digest] != 1:
            continue
        envelope = envelopes.get(digest)
        details[digest.hex()] = {
            "envelope_xdr": envelope.to_xdr() if envelope is not None else None,
            "result_xdr": processing.result.result.to_xdr(),
            "metadata_xdr": processing.tx_apply_processing.to_xdr(),
        }
    return {"transaction_xdr": details} if details else {}
