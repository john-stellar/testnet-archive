"""Project recorded contract-emitting events from transaction metadata."""

from collections import Counter
from hashlib import sha256

from stellar_sdk import StrKey, xdr

from event_order import ordered_events


def event_value(value):
    raw = value.to_xdr_bytes()
    if len(raw) <= 512:
        return {"xdr_hex": raw.hex()}
    return {"type": value.type.name, "xdr_bytes": len(raw),
            "sha256": sha256(raw).hexdigest()}


def indexed_contract_events(arm):
    """Keep transaction-local event positions and ordered SCVal topics.

    Diagnostic events are a separate stream, not committed event evidence.
    A missing transaction entry indicates unavailable or ambiguous metadata.
    """
    hashes = [p.result.transaction_hash.hash for p in arm.tx_processing]
    counts = Counter(hashes)
    rows = {}
    for digest, processing in zip(hashes, arm.tx_processing):
        meta = processing.tx_apply_processing
        if counts[digest] != 1 or meta.v not in (3, 4):
            continue
        events, _ = ordered_events(meta)
        recorded = []
        for item in events:
            event = xdr.ContractEvent.from_xdr_bytes(item.event_xdr)
            if event.contract_id is None:
                continue
            body = event.body.v0
            recorded.append({
                "address": StrKey.encode_contract(event.contract_id.to_xdr_bytes()),
                "event_index": item.event_index,
                "type": int(event.type),
                "source": item.source,
                "source_index": item.source_index,
                "operation_index": item.operation_index,
                "stage": item.stage,
                "topics": [event_value(topic) for topic in body.topics],
                "data": event_value(body.data),
            })
        rows[digest.hex()] = recorded
    return rows
