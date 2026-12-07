"""Extract memo and precondition XDR from hash-matched transaction envelopes."""

import struct

from stellar_sdk import xdr

from ledger_order import _envelopes, envelope_hash


def transaction_conditions(envelope):
    """Use the inner transaction for fee bumps; normalize legacy time bounds."""
    kind = envelope.type
    if kind == xdr.EnvelopeType.ENVELOPE_TYPE_TX_V0:
        tx = envelope.v0.tx
        conditions = (struct.pack(">i", 1) + tx.time_bounds.to_xdr_bytes()
                      if tx.time_bounds is not None else bytes(4))
    elif kind in (xdr.EnvelopeType.ENVELOPE_TYPE_TX,
                  xdr.EnvelopeType.ENVELOPE_TYPE_TX_FEE_BUMP):
        tx = (envelope.v1.tx if kind == xdr.EnvelopeType.ENVELOPE_TYPE_TX else
              envelope.fee_bump.tx.inner_tx.v1.tx)
        conditions = tx.cond.to_xdr_bytes()
    else:
        raise ValueError("Unsupported transaction envelope")
    return {"memo_xdr": tx.memo.to_xdr_bytes().hex(),
            "preconditions_xdr": conditions.hex()}


def indexed_transaction_conditions(record, arm):
    """Only attach details to an unambiguous processing hash in this ledger.

    Missing envelopes are not equivalent to a transaction with no conditions.
    Keep hash-only indexes readable, including partial historical observations.
    """
    hashes = {processing.result.transaction_hash.hash for processing in arm.tx_processing}
    matches, ambiguous = {}, set()
    for envelope in _envelopes(record, arm):
        digest = envelope_hash(envelope)
        if digest not in hashes:
            continue
        if digest in matches:
            ambiguous.add(digest)
        matches[digest] = envelope
    details = {digest.hex(): transaction_conditions(envelope)
               for digest, envelope in matches.items() if digest not in ambiguous}
    return {"transaction_memo_preconditions": details} if details else {}
