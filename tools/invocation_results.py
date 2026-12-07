"""Retain a return SCVal only when the recorded invocation is unambiguous."""

from collections import Counter
from hashlib import sha256

from ledger_order import _envelopes, _operations, envelope_hash
from operation_offers import result_vector

MAX_RETURN_BYTES = 512


def return_value(meta):
    """V3 has a required return value; V4 can omit it. Void is a real value."""
    if meta.v not in (3, 4):
        return None
    soroban = getattr(meta, f"v{meta.v}").soroban_meta
    return None if soroban is None else soroban.return_value


def indexed_invocation_results(record, arm):
    """Associate transaction-level return metadata with a single applied call.

    Never attribute an upload, constructor, internal call, or failed transaction's
    return value to a submitted direct invocation. Preserve original SCVal XDR.
    """
    hashes = [p.result.transaction_hash.hash for p in arm.tx_processing]
    counts = Counter(hashes)
    positions = {digest: i for i, digest in enumerate(hashes) if counts[digest] == 1}
    matches = {}
    for envelope in _envelopes(record, arm):
        digest = envelope_hash(envelope)
        if digest in positions:
            matches[digest] = None if digest in matches else envelope

    rows = {}
    for digest, envelope in matches.items():
        if envelope is None:
            continue
        operations = _operations(envelope)
        if len(operations) != 1:
            continue
        body = operations[0].body
        if body.type.name != "INVOKE_HOST_FUNCTION":
            continue
        host = body.invoke_host_function_op.host_function
        if (host.type.name != "HOST_FUNCTION_TYPE_INVOKE_CONTRACT" or
                host.invoke_contract.contract_address.type.name != "SC_ADDRESS_TYPE_CONTRACT"):
            continue
        processing = arm.tx_processing[positions[digest]]
        vector, committed = result_vector(envelope, processing.result.result, operations)
        if not committed or vector is None or vector[0].tr is None:
            continue
        result = vector[0].tr.invoke_host_function_result
        if int(result.code) != 0:
            continue
        value = return_value(processing.tx_apply_processing)
        if value is None:
            continue
        raw = value.to_xdr_bytes()
        rows[digest.hex()] = ({"xdr_hex": raw.hex()} if len(raw) <= MAX_RETURN_BYTES else {
            "type": value.type.name, "xdr_bytes": len(raw), "sha256": sha256(raw).hexdigest(),
        })
    return {"transaction_invocation_results": rows} if rows else {}
