"""Project submitted account configuration fields, not resulting account state."""

from stellar_sdk import StrKey

from monetary_values import xdr_integer
from operation_transfers import effective_source


def opaque_hex(value):
    raw = value.to_xdr_bytes()
    length = int.from_bytes(raw[:4], "big")
    return raw[4:4 + length].hex()


def configuration_details(envelope, operation):
    body = operation.body
    kind = body.type.name
    if kind not in ("SET_OPTIONS", "MANAGE_DATA", "BUMP_SEQUENCE"):
        return None
    row = {"source": effective_source(envelope, operation)}
    if kind == "SET_OPTIONS":
        op = body.set_options_op
        if op.inflation_dest is not None:
            row["inflation_destination"] = StrKey.encode_ed25519_public_key(
                op.inflation_dest.to_xdr_bytes()[-32:])
        for field in ("clear_flags", "set_flags", "master_weight", "low_threshold",
                      "med_threshold", "high_threshold"):
            value = getattr(op, field)
            if value is not None:
                row[field] = xdr_integer(value)
        if op.home_domain is not None:
            row["home_domain_hex"] = opaque_hex(op.home_domain)
        if op.signer is not None:
            row["signer"] = {"key_xdr": op.signer.key.to_xdr_bytes().hex(),
                             "weight": xdr_integer(op.signer.weight)}
    elif kind == "MANAGE_DATA":
        op = body.manage_data_op
        row["name_hex"] = opaque_hex(op.data_name)
        row["value_hex"] = None if op.data_value is None else opaque_hex(op.data_value)
    else:
        row["bump_to"] = str(int.from_bytes(
            body.bump_sequence_op.bump_to.to_xdr_bytes(), "big", signed=True))
    return row
