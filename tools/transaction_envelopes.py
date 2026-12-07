"""Project envelope identity without mistaking fee-bump inner hashes for applied rows."""

from collections import Counter

from stellar_sdk import StrKey, xdr

from ledger_order import _envelopes, envelope_hash


def muxed_address(account):
    if account.ed25519 is not None:
        return StrKey.encode_ed25519_public_key(account.ed25519.uint256)
    # XDR stores the ID before the key; StrKey stores the key before the ID.
    payload = account.med25519.to_xdr_bytes()
    return StrKey.encode_med25519_public_key(payload[8:] + payload[:8])


def envelope_details(envelope):
    kind = envelope.type
    if kind == xdr.EnvelopeType.ENVELOPE_TYPE_TX_V0:
        return {"type": "v0"}
    if kind == xdr.EnvelopeType.ENVELOPE_TYPE_TX:
        return {"type": "v1"}
    if kind != xdr.EnvelopeType.ENVELOPE_TYPE_TX_FEE_BUMP:
        raise ValueError("Unsupported transaction envelope")
    bump = envelope.fee_bump.tx
    inner = bump.inner_tx.v1
    inner_envelope = xdr.TransactionEnvelope(xdr.EnvelopeType.ENVELOPE_TYPE_TX, v1=inner)
    return {
        "type": "fee-bump",
        "fee_source": muxed_address(bump.fee_source),
        "inner_hash": envelope_hash(inner_envelope).hex(),
        "inner_source": muxed_address(inner.tx.source_account),
        "inner_sequence": str(int.from_bytes(inner.tx.seq_num.to_xdr_bytes(), "big", signed=True)),
        "inner_fee_bid_stroops": str(inner.tx.fee.uint32),
        "inner_operation_count": len(inner.tx.operations),
    }


def indexed_transaction_envelopes(record, arm):
    """Only project uniquely matched envelopes and processing results."""
    counts = Counter(tx.result.transaction_hash.hash for tx in arm.tx_processing)
    matches = {}
    for envelope in _envelopes(record, arm):
        digest = envelope_hash(envelope)
        if counts[digest] == 1:
            matches[digest] = None if digest in matches else envelope
    details = {digest.hex(): envelope_details(envelope)
               for digest, envelope in matches.items() if envelope is not None}
    return {"transaction_envelopes": details} if details else {}
