"""Lossless JSON projection of Soroban values retained as XDR."""

from stellar_sdk import xdr


# XDR integer arms contain contiguous big-endian limbs, with the signed
# high limb carrying the sign for signed integers. Never use float.
INTEGER_TYPES = {
    xdr.SCValType.SCV_U32: (4, False),
    xdr.SCValType.SCV_I32: (4, True),
    xdr.SCValType.SCV_U64: (8, False),
    xdr.SCValType.SCV_I64: (8, True),
    xdr.SCValType.SCV_TIMEPOINT: (8, False),
    xdr.SCValType.SCV_DURATION: (8, False),
    xdr.SCValType.SCV_U128: (16, False),
    xdr.SCValType.SCV_I128: (16, True),
    xdr.SCValType.SCV_U256: (32, False),
    xdr.SCValType.SCV_I256: (32, True),
}


def project_scval(value):
    """Preserve the discriminant and exact integer as a JSON-safe string.

    Vectors and maps retain their order, including integer map keys.
    Other arms retain their exact XDR instead of guessing a native type.
    """
    kind = value.type
    result = {"type": kind.name}
    if kind in INTEGER_TYPES:
        width, signed = INTEGER_TYPES[kind]
        payload = value.to_xdr_bytes()[4:]
        if len(payload) != width:
            raise ValueError("Invalid Soroban integer width")
        result["value"] = str(int.from_bytes(payload, "big", signed=signed))
    elif kind == xdr.SCValType.SCV_VEC:
        result["value"] = (None if value.vec is None else
                           [project_scval(item) for item in value.vec.sc_vec])
    elif kind == xdr.SCValType.SCV_MAP:
        result["value"] = (None if value.map is None else [
            {"key": project_scval(entry.key), "value": project_scval(entry.val)}
            for entry in value.map.sc_map
        ])
    else:
        result["xdr"] = value.to_xdr()
    return result


def decode_scval(payload):
    """Decode one complete canonical SCVal, rejecting trailing bytes."""
    payload = bytes(payload)
    value = xdr.SCVal.from_xdr_bytes(payload)
    if value.to_xdr_bytes() != payload:
        raise ValueError("Noncanonical SCVal XDR")
    return project_scval(value)


def read_contract_event_values(connection, event_id):
    """Project the retained event's ordered topics and data; None if absent."""
    row = connection.execute(
        "SELECT event_xdr FROM archive_contract_events WHERE id = %s",
        (event_id,)).fetchone()
    if row is None:
        return None
    payload = bytes(row[0])
    event = xdr.ContractEvent.from_xdr_bytes(payload)
    if event.to_xdr_bytes() != payload or event.body.v != 0:
        raise ValueError("Invalid or unsupported contract event XDR")
    body = event.body.v0
    return {"topics": [project_scval(topic) for topic in body.topics],
            "data": project_scval(body.data)}
