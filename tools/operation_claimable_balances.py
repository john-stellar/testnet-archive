"""Describe claimable balance requests and hash-aligned recorded outcomes."""

from collections import Counter

from stellar_sdk import StrKey

from ledger_order import _envelopes, _operations, envelope_hash
from operation_offers import result_vector
from operation_transfers import amount, asset_identity, effective_source

FIELDS = {
    "CREATE_CLAIMABLE_BALANCE": ("create_claimable_balance_op", "create_claimable_balance_result"),
    "CLAIM_CLAIMABLE_BALANCE": ("claim_claimable_balance_op", "claim_claimable_balance_result"),
    "CLAWBACK_CLAIMABLE_BALANCE": ("clawback_claimable_balance_op", "clawback_claimable_balance_result"),
}


def predicate_details(predicate, depth=0):
    """Retain the submitted logical tree, with an explicit depth-limited preview."""
    if depth >= 32:
        return {"kind": "truncated"}
    kind = int(predicate.type)
    if kind == 0:
        return {"kind": "unconditional"}
    if kind in (1, 2, 3):
        children = (predicate.and_predicates if kind == 1 else
                    predicate.or_predicates if kind == 2 else
                    [] if predicate.not_predicate is None else [predicate.not_predicate])
        return {"kind": {1: "and", 2: "or", 3: "not"}[kind],
                "children": [predicate_details(child, depth + 1) for child in children]}
    return {"kind": "absolute" if kind == 4 else "relative",
            "seconds": str(int.from_bytes(predicate.to_xdr_bytes()[-8:], "big", signed=True))}


def submitted(envelope, operation):
    kind = operation.body.type.name
    op = getattr(operation.body, FIELDS[kind][0])
    row = {"source": effective_source(envelope, operation)}
    if kind == "CREATE_CLAIMABLE_BALANCE":
        return {**row, "asset": asset_identity(op.asset), "amount": amount(op.amount),
                "claimants": [{"destination": StrKey.encode_ed25519_public_key(
                    claimant.v0.destination.to_xdr_bytes()[-32:]),
                    "predicate": predicate_details(claimant.v0.predicate)}
                    for claimant in op.claimants]}
    # Keep the complete typed ClaimableBalanceID, including its discriminator.
    return {**row, "balance_id": op.balance_id.to_xdr_bytes().hex()}


def outcome(result, kind, committed):
    if result is None:
        return None
    if result.tr is None:
        return {"code": result.code.name, "status": "failed", "balance_id": None}
    inner = getattr(result.tr, FIELDS[kind][1])
    success = int(inner.code) == 0
    balance_id = (inner.to_xdr_bytes()[4:].hex()
                  if success and kind == "CREATE_CLAIMABLE_BALANCE" else None)
    return {"code": inner.code.name,
            "status": ("success" if committed else "rolled-back") if success else "failed",
            "balance_id": balance_id}


def indexed_operation_claimable_balances(record, arm):
    counts = Counter(p.result.transaction_hash.hash for p in arm.tx_processing)
    results = {p.result.transaction_hash.hash: p.result.result for p in arm.tx_processing}
    matches = {}
    for envelope in _envelopes(record, arm):
        digest = envelope_hash(envelope)
        if counts[digest] == 1:
            matches[digest] = None if digest in matches else envelope
    details = {}
    for digest, envelope in matches.items():
        if envelope is None:
            continue
        operations = _operations(envelope)
        if not any(op.body.type.name in FIELDS for op in operations):
            continue
        vector, committed = result_vector(envelope, results[digest], operations)
        details[digest.hex()] = [
            {**submitted(envelope, op),
             "result": outcome(None if vector is None else vector[i], op.body.type.name, committed)}
            if op.body.type.name in FIELDS else None
            for i, op in enumerate(operations)]
    return {"transaction_operation_claimable_balances": details} if details else {}
