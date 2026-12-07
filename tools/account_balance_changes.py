"""Project recorded classic account and trustline balance mutations."""

from stellar_sdk import xdr

from ledger_changes import extract_ledger_changes
from operation_transfers import amount
from operation_trustlines import account_id, trust_asset

MAX_ROWS = 100


def snapshot(entry):
    data = entry.data
    if data.type == xdr.LedgerEntryType.ACCOUNT:
        return {"balance": amount(data.account.balance)}
    line = data.trust_line
    return {"balance": amount(line.balance), "limit": amount(line.limit),
            "flags": line.flags.uint32}


def indexed_account_balance_changes(record, arm):
    """Keep original stream positions and only locally observed prior values."""
    accounts = {}
    success = (xdr.TransactionResultCode.txSUCCESS,
               xdr.TransactionResultCode.txFEE_BUMP_INNER_SUCCESS)
    for stream in extract_ledger_changes(record):
        if (stream.scope == "operation" and
                arm.tx_processing[stream.transaction_index].result.result.result.code not in success):
            continue
        prior = {}
        for change in stream.changes:
            raw = change.ledger_key_xdr
            kind = int.from_bytes(raw[:4], "big")
            if kind not in (0, 1):
                continue
            key = xdr.LedgerKey.from_xdr_bytes(raw)
            body = xdr.LedgerEntryChange.from_xdr_bytes(change.change_xdr)
            mutation = change.change_type
            if mutation == 3:
                prior[raw] = snapshot(body.state)
                continue
            before = prior.pop(raw, None)
            if mutation == 0:
                before = None
            after = None if mutation == 2 else snapshot(
                getattr(body, {0: "created", 1: "updated", 4: "restored"}[mutation]))
            if after is not None:
                prior[raw] = after
            # Known non-balance account updates (e.g. sequence alone) are not
            # balance changes. Unknown prior images remain explicitly unknown.
            if mutation == 1 and before == after:
                continue
            identity = key.account if kind == 0 else key.trust_line
            account = account_id(identity.account_id)
            asset = {"kind": "native"} if kind == 0 else trust_asset(identity.asset)
            detail = accounts.setdefault(account, {"count": 0, "rows": []})
            detail["count"] += 1
            if len(detail["rows"]) < MAX_ROWS:
                detail["rows"].append({
                    "asset": asset, "entry_type": kind, "change": mutation,
                    "before": before, "after": after, "scope": stream.scope,
                    "transaction_index": stream.transaction_index,
                    "operation_index": stream.operation_index,
                    "upgrade_index": stream.upgrade_index,
                    "stream_index": stream.stream_index,
                    "change_index": change.change_index,
                })
    # Presence of an empty map distinguishes an inspected ledger from a legacy index.
    return {"account_balance_changes": accounts}
