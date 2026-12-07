"""Preserve complete operation XDR when the explorer lacks a type decoder."""

# The web type catalog recognizes the original classic and Soroban codes.
# Keep this boundary explicit rather than deriving it from the installed SDK:
# a later SDK may already decode a type the explorer does not recognize.
KNOWN_OPERATION_CODES = frozenset(range(27))


def raw_operation_details(operation):
    code = int(operation.body.type)
    if code in KNOWN_OPERATION_CODES:
        return None
    return {"type_code": code, "operation_xdr": operation.to_xdr()}
