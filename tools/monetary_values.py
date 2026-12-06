"""Exact monetary projections; canonical XDR remains the archive source of truth."""


def xdr_integer(value):
    """Decode a typed XDR integer without passing through a float.

    Classic amounts are signed i64; ordinary envelope fees are u32, while
    fee-bump bids and charged fees are i64. Soroban token amounts may be i128.
    The caller must identify the field's monetary semantics and asset.
    """
    from stellar_sdk import xdr

    formats = {
        xdr.Int64: (8, True),
        xdr.Uint32: (4, False),
        xdr.Uint64: (8, False),
        xdr.Int128Parts: (16, True),
        xdr.UInt128Parts: (16, False),
    }
    if type(value) not in formats:
        raise TypeError("Expected a supported typed XDR integer")
    width, signed = formats[type(value)]
    payload = value.to_xdr_bytes()
    if len(payload) != width:
        raise ValueError("Unexpected XDR integer width")
    return int.from_bytes(payload, "big", signed=signed)


def base_units_string(units):
    """Use a decimal integer string at JSON/JavaScript boundaries."""
    if type(units) is not int:
        raise TypeError("Monetary base units must be an exact integer")
    return str(units)


def classic_amount_string(stroops):
    """Format a signed classic amount at exactly seven decimal places."""
    base_units_string(stroops)
    if not -(1 << 63) <= stroops < (1 << 63):
        raise ValueError("Classic amount is outside the signed i64 range")
    whole, fractional = divmod(abs(stroops), 10_000_000)
    sign = "-" if stroops < 0 else ""
    return f"{sign}{whole}.{fractional:07d}"
