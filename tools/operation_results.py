"""Project observed operation results and committed operation-local mutation counts."""

from collections import Counter

from stellar_sdk import xdr

from ledger_changes import extract_ledger_changes
from ledger_order import _envelopes, _operations, envelope_hash
from operation_offers import result_vector


def code_fields(code):
    return {"name": code.name, "code": int(code)}


def operation_result(result, committed, stream):
    inner = None
    if result.tr is not None:
        # The generated XDR union has exactly one populated result arm.
        arm, = (value for value in vars(result.tr).values() if hasattr(value, "code"))
        inner = code_fields(arm.code)
    applied = committed and inner is not None and inner["code"] == 0
    effects = None
    if applied and stream is not None:
        counts = Counter(
            (change.change_type, xdr.LedgerKey.from_xdr_bytes(change.ledger_key_xdr).type.name)
            for change in stream.changes if change.change_type in (0, 1, 2, 4)
        )
        effects = [[kind, entry, count] for (kind, entry), count in sorted(counts.items())]
    return {"outer": code_fields(result.code), "inner": inner,
            "applied": applied, "effects": effects}


def indexed_operation_results(record, arm):
    """Join unique envelope hashes and aligned result and metadata vectors."""
    hashes = [processing.result.transaction_hash.hash for processing in arm.tx_processing]
    counts = Counter(hashes)
    positions = {digest: i for i, digest in enumerate(hashes) if counts[digest] == 1}
    matches = {}
    for envelope in _envelopes(record, arm):
        digest = envelope_hash(envelope)
        if digest in positions:
            matches[digest] = None if digest in matches else envelope
    streams = {}
    for stream in extract_ledger_changes(record):
        if stream.scope == "operation":
            streams.setdefault(stream.transaction_index, {})[stream.operation_index] = stream
    details = {}
    for digest, envelope in matches.items():
        if envelope is None:
            continue
        operations = _operations(envelope)
        pos = positions[digest]
        vector, committed = result_vector(envelope, arm.tx_processing[pos].result.result, operations)
        if vector is None or not operations:
            continue
        by_operation = streams.get(pos, {})
        aligned = set(by_operation) == set(range(len(operations)))
        details[digest.hex()] = [
            operation_result(result, committed, by_operation[i] if aligned else None)
            for i, result in enumerate(vector)
        ]
    return {"transaction_operation_results": details} if details else {}
