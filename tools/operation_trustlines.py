"""Project trustline requests and recorded operation-local committed mutations."""

from collections import Counter
from hashlib import sha256

from stellar_sdk import StrKey, xdr

from ledger_changes import extract_ledger_changes
from ledger_order import _envelopes, _operations, envelope_hash
from operation_offers import result_vector
from operation_transfers import amount, asset_identity, effective_source

KINDS = {"CHANGE_TRUST", "ALLOW_TRUST", "SET_TRUST_LINE_FLAGS"}
MAX_ROWS = 100


def trust_asset(asset, parameters=False):
    """Pool-share change-trust parameters hash to the corresponding pool ID."""
    if int(asset.type) == 3:
        payload = asset.to_xdr_bytes()[4:]
        return {"kind": "pool", "pool_id": sha256(payload).hexdigest() if parameters else payload.hex()}
    return asset_identity(asset)


def account_id(value):
    return StrKey.encode_ed25519_public_key(value.to_xdr_bytes()[-32:])


def submitted(envelope, operation):
    kind = operation.body.type.name
    source = effective_source(envelope, operation)
    if kind == "CHANGE_TRUST":
        op = operation.body.change_trust_op
        return {"source": source, "asset": trust_asset(op.line, parameters=True),
                "limit": amount(op.limit)}
    if kind == "ALLOW_TRUST":
        op = operation.body.allow_trust_op
        # AssetCode contains only the code; the operation source is the issuer.
        return {"source": source, "trustor": account_id(op.trustor),
                "code_hex": op.asset.to_xdr_bytes()[4:].hex(), "authorize": op.authorize.uint32}
    op = operation.body.set_trust_line_flags_op
    return {"source": source, "trustor": account_id(op.trustor),
            "asset": asset_identity(op.asset), "set_flags": op.set_flags.uint32,
            "clear_flags": op.clear_flags.uint32}


def snapshot(entry):
    line = entry.data.trust_line
    return {"limit": amount(line.limit), "flags": line.flags.uint32}


def recorded_changes(stream):
    """Use only prior images from this operation, never from a neighboring one."""
    prior, rows, count = {}, [], 0
    for change in stream.changes:
        key_bytes = change.ledger_key_xdr
        if int.from_bytes(key_bytes[:4], "big") != int(xdr.LedgerEntryType.TRUSTLINE):
            continue
        key = xdr.LedgerKey.from_xdr_bytes(key_bytes).trust_line
        body = xdr.LedgerEntryChange.from_xdr_bytes(change.change_xdr)
        kind = change.change_type
        if kind == 3:
            prior[key_bytes] = snapshot(body.state)
            continue
        if kind not in (0, 1, 2, 4):
            continue
        before = prior.pop(key_bytes, None)
        after = None if kind == 2 else snapshot(getattr(body, {0: "created", 1: "updated", 4: "restored"}[kind]))
        count += 1
        if len(rows) < MAX_ROWS:
            rows.append({"account": account_id(key.account_id), "asset": trust_asset(key.asset),
                         "change_index": change.change_index, "change": kind,
                         "before": before, "after": after})
        if after is not None:
            prior[key_bytes] = after
    return {"count": count, "rows": rows}


def indexed_operation_trustlines(record, arm):
    hashes = [p.result.transaction_hash.hash for p in arm.tx_processing]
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
        if not any(op.body.type.name in KINDS for op in operations):
            continue
        pos = positions[digest]
        vector, committed = result_vector(envelope, arm.tx_processing[pos].result.result, operations)
        by_operation = streams.get(pos, {})
        aligned = set(by_operation) == set(range(len(operations)))
        rows = []
        for i, op in enumerate(operations):
            if op.body.type.name not in KINDS:
                rows.append(None)
                continue
            status = "unavailable"
            if vector is not None:
                result = vector[i]
                # All three inner result unions have a signed result-code discriminator
                # immediately after their OperationType. Non-inner codes have no arm.
                success = (result.tr is not None and int(result.code) == 0 and
                           int.from_bytes(result.tr.to_xdr_bytes()[4:8], "big", signed=True) == 0)
                status = ("success" if committed else "rolled-back") if success else "failed"
            rows.append({**submitted(envelope, op), "status": status,
                         "changes": recorded_changes(by_operation[i])
                         if status == "success" and aligned else None})
        details[digest.hex()] = rows
    return {"transaction_operation_trustlines": details} if details else {}
