"""Project public decorated signature bytes without inferring signer identity."""
from collections import Counter

from stellar_sdk import xdr

from ledger_order import _envelopes, envelope_hash


def signature_rows(signatures):
    rows = []
    for signature in signatures:
        # DecoratedSignature = four-byte hint, then variable opaque<64>.
        # Preserve the payload, not its XDR length or alignment padding.
        raw = signature.to_xdr_bytes()
        length = int.from_bytes(raw[4:8], "big")
        rows.append({"hint": raw[:4].hex(), "signature": raw[8:8 + length].hex()})
    return rows


def envelope_signatures(envelope):
    """Keep the two fee-bump signature vectors separate and ordered."""
    if envelope.type == xdr.EnvelopeType.ENVELOPE_TYPE_TX_V0:
        return {"envelope": signature_rows(envelope.v0.signatures)}
    if envelope.type == xdr.EnvelopeType.ENVELOPE_TYPE_TX:
        return {"envelope": signature_rows(envelope.v1.signatures)}
    if envelope.type == xdr.EnvelopeType.ENVELOPE_TYPE_TX_FEE_BUMP:
        bump = envelope.fee_bump
        return {"envelope": signature_rows(bump.signatures),
                "inner": signature_rows(bump.tx.inner_tx.v1.signatures)}
    raise ValueError("Unsupported transaction envelope")


def indexed_transaction_signatures(record, arm):
    """Match unique processing hashes; omit missing or ambiguous envelopes."""
    counts = Counter(tx.result.transaction_hash.hash for tx in arm.tx_processing)
    matches, ambiguous = {}, set()
    for envelope in _envelopes(record, arm):
        digest = envelope_hash(envelope)
        if counts[digest] != 1:
            continue
        if digest in matches:
            ambiguous.add(digest)
        matches[digest] = envelope
    details = {digest.hex(): envelope_signatures(envelope)
               for digest, envelope in matches.items() if digest not in ambiguous}
    return {"transaction_signatures": details} if details else {}
