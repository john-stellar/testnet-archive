"""Project offer intent and recorded result arms without inventing trades."""

from collections import Counter

from stellar_sdk import StrKey, xdr

from ledger_order import _envelopes, _operations, envelope_hash
from monetary_values import base_units_string, xdr_integer

OFFER_FIELDS = {
    "MANAGE_SELL_OFFER": ("manage_sell_offer_op", "manage_sell_offer_result"),
    "MANAGE_BUY_OFFER": ("manage_buy_offer_op", "manage_buy_offer_result"),
    "CREATE_PASSIVE_SELL_OFFER": ("create_passive_sell_offer_op", "create_passive_sell_offer_result"),
}


def exact(value):
    return base_units_string(xdr_integer(value))


def asset_label(asset):
    raw = asset.to_xdr_bytes()
    if int(asset.type) == 0:
        return "XLM"
    # Preserve malformed submitted asset codes without confusing them with valid codes.
    code = raw[4:-36]
    name = code.rstrip(b"\x00")
    if not name or not name.isalnum() or code != name.ljust(len(code), b"\x00"):
        name = "hex:" + code.hex()
    else:
        name = name.decode("ascii")
    return name + ":" + StrKey.encode_ed25519_public_key(raw[-32:])


def price(value):
    return [value.n.int32, value.d.int32]


def claim_details(claim):
    kind = int(claim.type)
    if kind == 0:
        atom = claim.v0
        party = {"seller": StrKey.encode_ed25519_public_key(atom.seller_ed25519.uint256),
                 "offer_id": exact(atom.offer_id)}
    elif kind == 1:
        atom = claim.order_book
        party = {"seller": StrKey.encode_ed25519_public_key(atom.seller_id.to_xdr_bytes()[-32:]),
                 "offer_id": exact(atom.offer_id)}
    elif kind == 2:
        atom = claim.liquidity_pool
        party = {"pool_id": atom.liquidity_pool_id.to_xdr_bytes().hex()}
    else:
        raise ValueError("Unsupported offer claim arm")
    return {"kind": kind, **party,
            "sold": asset_label(atom.asset_sold), "sold_units": exact(atom.amount_sold),
            "bought": asset_label(atom.asset_bought), "bought_units": exact(atom.amount_bought)}


def result_vector(envelope, transaction_result, operations):
    """Match only aligned vectors; verify the fee-bump inner identity too."""
    result = transaction_result.result
    codes = xdr.TransactionResultCode
    successful = result.code in (codes.txSUCCESS, codes.txFEE_BUMP_INNER_SUCCESS)
    if envelope.type == xdr.EnvelopeType.ENVELOPE_TYPE_TX_FEE_BUMP:
        if result.code not in (codes.txFEE_BUMP_INNER_SUCCESS, codes.txFEE_BUMP_INNER_FAILED):
            return None, False
        pair = result.inner_result_pair
        inner = xdr.TransactionEnvelope(xdr.EnvelopeType.ENVELOPE_TYPE_TX,
                                        v1=envelope.fee_bump.tx.inner_tx.v1)
        if pair.transaction_hash.hash != envelope_hash(inner):
            return None, False
        result = pair.result.result
        if successful != (result.code == codes.txSUCCESS):
            return None, False
    if result.code not in (codes.txSUCCESS, codes.txFAILED):
        return None, False
    if result.results is None or len(result.results) != len(operations):
        return None, False
    # A non-inner result has no operation discriminator. For inner results,
    # reject the entire vector if any positional type disagrees.
    if any(item.tr is not None and item.tr.type != op.body.type
           for op, item in zip(operations, result.results)):
        return None, False
    return result.results, successful


def offer_result(operation_result, result_field, successful):
    if operation_result is None:
        return None
    if operation_result.tr is None:
        return {"code": operation_result.code.name, "effect": None,
                "remaining": None, "claims": None, "committed": False}
    result = getattr(operation_result.tr, result_field)
    if int(result.code) != 0:
        return {"code": result.code.name, "effect": None,
                "remaining": None, "claims": None, "committed": False}
    success = result.success
    remaining = success.offer.offer
    return {
        "code": result.code.name, "effect": int(success.offer.effect),
        "committed": successful,
        "remaining": None if remaining is None else {
            "offer_id": exact(remaining.offer_id), "selling": asset_label(remaining.selling),
            "buying": asset_label(remaining.buying), "amount_units": exact(remaining.amount),
            "price": price(remaining.price),
        },
        "claims": [claim_details(claim) for claim in success.offers_claimed],
    }


def indexed_operation_offers(record, arm):
    """Join hash-qualified envelopes/results, keeping original operation positions."""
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
        if not any(op.body.type.name in OFFER_FIELDS for op in operations):
            continue
        vector, successful = result_vector(envelope, results[digest], operations)
        offers = []
        for index, op in enumerate(operations):
            kind = op.body.type.name
            if kind not in OFFER_FIELDS:
                offers.append(None)
                continue
            body_field, result_field = OFFER_FIELDS[kind]
            body = getattr(op.body, body_field)
            offer_id = "0" if kind == "CREATE_PASSIVE_SELL_OFFER" else exact(body.offer_id)
            amount = exact(body.buy_amount if kind == "MANAGE_BUY_OFFER" else body.amount)
            offers.append({
                "offer_id": offer_id, "selling": asset_label(body.selling),
                "buying": asset_label(body.buying), "amount_units": amount, "price": price(body.price),
                "result": offer_result(None if vector is None else vector[index], result_field, successful),
            })
        details[digest.hex()] = offers
    return {"transaction_operation_offers": details} if details else {}
