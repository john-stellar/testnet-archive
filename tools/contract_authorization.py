"""Bounded observations of submitted Soroban authorization, not verification."""

from stellar_sdk import StrKey

MAX_ENTRIES = 8
MAX_NODES = 16


def address_details(address):
    raw = address.to_xdr_bytes()
    kind = address.type.name
    if kind == "SC_ADDRESS_TYPE_CONTRACT":
        return {"type": kind, "address": StrKey.encode_contract(raw[-32:])}
    if kind == "SC_ADDRESS_TYPE_ACCOUNT" and len(raw) == 40:
        return {"type": kind, "address": StrKey.encode_ed25519_public_key(raw[-32:])}
    return {"type": kind, "address_xdr": address.to_xdr()}


def invocation_preview(root):
    """Keep preorder, parent coordinates, and child counts; never infer execution."""
    nodes = []
    pending = [(root, None)]
    while pending and len(nodes) < MAX_NODES:
        invocation, parent = pending.pop()
        function = invocation.function
        kind = function.type.name
        children = invocation.sub_invocations
        row = {"parent": parent, "kind": kind, "child_count": len(children)}
        if kind == "SOROBAN_AUTHORIZED_FUNCTION_TYPE_CONTRACT_FN":
            call = function.contract_fn
            raw = call.function_name.to_xdr_bytes()
            size = int.from_bytes(raw[:4], "big")
            row.update({"target": address_details(call.contract_address),
                        "function_hex": raw[4:4 + size].hex(),
                        "argument_count": len(call.args)})
        pos = len(nodes)
        nodes.append(row)
        # Only enqueue children that could fit in the remaining preview.
        pending.extend((child, pos) for child in reversed(children[:MAX_NODES - len(nodes)]))
    return nodes


def authorization_details(operation):
    if operation.body.type.name != "INVOKE_HOST_FUNCTION":
        return None
    entries = operation.body.invoke_host_function_op.auth
    rows = []
    for entry in entries[:MAX_ENTRIES]:
        credentials = entry.credentials
        kind = credentials.type.name
        row = {"credentials": kind, "invocations": invocation_preview(entry.root_invocation)}
        if kind == "SOROBAN_CREDENTIALS_ADDRESS":
            address = credentials.address
            row.update({"authorizer": address_details(address.address),
                        "nonce": str(int.from_bytes(address.nonce.to_xdr_bytes(), "big", signed=True)),
                        "expiration_ledger": address.signature_expiration_ledger.uint32,
                        "signature_type": address.signature.type.name})
        rows.append(row)
    return rows
