"""Describe submitted classic transfers without asserting that they executed."""

from stellar_sdk import StrKey, xdr

from monetary_values import base_units_string, xdr_integer
from transaction_envelopes import muxed_address


def asset_identity(asset):
    """Preserve exact asset code bytes even in invalid submitted operations."""
    raw = asset.to_xdr_bytes()
    if int(asset.type) == 0:
        return {"kind": "native"}
    return {"kind": "credit", "code_hex": raw[4:-36].hex(),
            "issuer": StrKey.encode_ed25519_public_key(raw[-32:])}


def effective_source(envelope, operation):
    if operation.source_account is not None:
        return muxed_address(operation.source_account)
    if envelope.type == xdr.EnvelopeType.ENVELOPE_TYPE_TX_V0:
        return StrKey.encode_ed25519_public_key(envelope.v0.tx.to_xdr_bytes()[:32])
    if envelope.type == xdr.EnvelopeType.ENVELOPE_TYPE_TX:
        return muxed_address(envelope.v1.tx.source_account)
    return muxed_address(envelope.fee_bump.tx.inner_tx.v1.tx.source_account)


def amount(value):
    return base_units_string(xdr_integer(value))


def transfer_details(envelope, operation):
    body = operation.body
    kind = body.type.name
    if kind not in ("PAYMENT", "PATH_PAYMENT_STRICT_SEND", "PATH_PAYMENT_STRICT_RECEIVE",
                    "CREATE_ACCOUNT", "ACCOUNT_MERGE", "CREATE_CLAIMABLE_BALANCE", "CLAWBACK",
                    "LIQUIDITY_POOL_DEPOSIT", "LIQUIDITY_POOL_WITHDRAW"):
        return None
    row = {"source": effective_source(envelope, operation)}
    if kind == "LIQUIDITY_POOL_DEPOSIT":
        op = body.liquidity_pool_deposit_op
        return {**row, "pool_id": op.liquidity_pool_id.to_xdr_bytes().hex(),
                "max_amount_a": amount(op.max_amount_a), "max_amount_b": amount(op.max_amount_b),
                "min_price": [op.min_price.n.int32, op.min_price.d.int32],
                "max_price": [op.max_price.n.int32, op.max_price.d.int32]}
    if kind == "LIQUIDITY_POOL_WITHDRAW":
        op = body.liquidity_pool_withdraw_op
        return {**row, "pool_id": op.liquidity_pool_id.to_xdr_bytes().hex(),
                "shares": amount(op.amount), "min_amount_a": amount(op.min_amount_a),
                "min_amount_b": amount(op.min_amount_b)}
    if kind == "PAYMENT":
        op = body.payment_op
        return {**row, "destination": muxed_address(op.destination),
                "asset": asset_identity(op.asset), "amount": amount(op.amount)}
    if kind in ("PATH_PAYMENT_STRICT_SEND", "PATH_PAYMENT_STRICT_RECEIVE"):
        strict_send = kind == "PATH_PAYMENT_STRICT_SEND"
        op = body.path_payment_strict_send_op if strict_send else body.path_payment_strict_receive_op
        return {**row, "destination": muxed_address(op.destination),
                "send_asset": asset_identity(op.send_asset), "dest_asset": asset_identity(op.dest_asset),
                "send_amount": amount(op.send_amount if strict_send else op.send_max),
                "dest_amount": amount(op.dest_min if strict_send else op.dest_amount),
                "path": [asset_identity(asset) for asset in op.path]}
    if kind == "CREATE_ACCOUNT":
        op = body.create_account_op
        return {**row, "destination": StrKey.encode_ed25519_public_key(op.destination.to_xdr_bytes()[-32:]),
                "asset": {"kind": "native"}, "amount": amount(op.starting_balance)}
    if kind == "ACCOUNT_MERGE":
        return {**row, "destination": muxed_address(body.destination)}
    if kind == "CREATE_CLAIMABLE_BALANCE":
        op = body.create_claimable_balance_op
        return {**row, "asset": asset_identity(op.asset), "amount": amount(op.amount)}
    op = body.clawback_op
    # ClawbackOp serializes asset, from (MuxedAccount), and amount.
    # Decode the typed source from its canonical bytes to avoid reserved-word field aliases.
    target = xdr.MuxedAccount.from_xdr_bytes(op.to_xdr_bytes()[len(op.asset.to_xdr_bytes()):-8])
    return {**row, "destination": muxed_address(target),
            "asset": asset_identity(op.asset), "amount": amount(op.amount)}
