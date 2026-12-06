"""Project recorded contract-emitting events from transaction metadata."""

from collections import Counter

from stellar_sdk import StrKey, xdr

from event_order import ordered_events


def event_value(value):
    # Preserve every original SCVal; the browser bounds its decoded preview.
    return {"xdr_hex": value.to_xdr_bytes().hex()}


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


def indexed_contract_diagnostics(arm):
    """Project diagnostic observations separately from committed event evidence."""
    hashes = [p.result.transaction_hash.hash for p in arm.tx_processing]
    counts = Counter(hashes)
    rows = {}
    for digest, processing in zip(hashes, arm.tx_processing):
        meta = processing.tx_apply_processing
        if counts[digest] != 1 or meta.v not in (3, 4):
            continue
        _, diagnostics = ordered_events(meta)
        recorded = []
        for item in diagnostics:
            diagnostic = xdr.DiagnosticEvent.from_xdr_bytes(item.diagnostic_xdr)
            event = diagnostic.event
            if event.contract_id is None:
                continue
            body = event.body.v0
            recorded.append({
                "address": StrKey.encode_contract(event.contract_id.to_xdr_bytes()),
                "diagnostic_index": item.diagnostic_index,
                "type": int(event.type),
                "in_successful_contract_call": diagnostic.in_successful_contract_call,
                "topics": [event_value(topic) for topic in body.topics],
                "data": event_value(body.data),
            })
        rows[digest.hex()] = recorded
    return rows
