"""Bounded, typed previews of submitted SCVal arguments, in envelope order."""

from hashlib import sha256

from stellar_sdk import StrKey

from soroban_values import INTEGER_TYPES, project_scval

MAX_ARGUMENTS = 16
MAX_ARGUMENT_BYTES = 512
MAX_DEPTH = 12


def argument_value(value, depth=0):
    raw = value.to_xdr_bytes()
    kind = value.type.name
    row = {"type": kind}
    if len(raw) > MAX_ARGUMENT_BYTES:
        return {**row, "xdr_bytes": len(raw), "sha256": sha256(raw).hexdigest()}
    if value.type in INTEGER_TYPES:
        return project_scval(value)
    if kind == "SCV_BOOL":
        return {**row, "value": bool(int.from_bytes(raw[4:], "big"))}
    if kind == "SCV_VOID":
        return {**row, "value": None}
    if kind in ("SCV_BYTES", "SCV_STRING", "SCV_SYMBOL"):
        size = int.from_bytes(raw[4:8], "big")
        return {**row, "hex": raw[8:8 + size].hex()}
    if kind == "SCV_ADDRESS":
        address = raw[4:]
        if len(address) == 36 and address[:4] == bytes.fromhex("00000001"):
            return {**row, "value": StrKey.encode_contract(address[4:])}
        if len(address) == 40 and address[:8] == bytes(8):
            return {**row, "value": StrKey.encode_ed25519_public_key(address[8:])}
    if depth < MAX_DEPTH:
        if kind == "SCV_VEC":
            return {**row, "value": None if value.vec is None else [
                argument_value(item, depth + 1) for item in value.vec.sc_vec]}
        if kind == "SCV_MAP":
            return {**row, "value": None if value.map is None else [
                {"key": argument_value(entry.key, depth + 1),
                 "value": argument_value(entry.val, depth + 1)}
                for entry in value.map.sc_map]}
    # Retain complete bytes for unsupported arms or depth-limited collections.
    return {**row, "xdr_hex": raw.hex()}


def invocation_arguments(values):
    return [argument_value(value) for value in values[:MAX_ARGUMENTS]]
