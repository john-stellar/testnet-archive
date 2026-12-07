"""Project recorded account entry creation and removal from ledger close metadata."""

from stellar_sdk import StrKey, xdr

from ledger_changes import extract_ledger_changes


def indexed_account_lifecycle(record, arm):
    rows = []
    success = (xdr.TransactionResultCode.txSUCCESS,
               xdr.TransactionResultCode.txFEE_BUMP_INNER_SUCCESS)
    for stream in extract_ledger_changes(record):
        pos = stream.transaction_index
        if (stream.scope == "operation" and
                arm.tx_processing[pos].result.result.result.code not in success):
            continue
        for change in stream.changes:
            key = change.ledger_key_xdr
            if change.change_type not in (0, 2) or key[:4] != bytes(4):
                continue
            # Canonical account LedgerKey: entry type, public-key type, Ed25519 bytes.
            if len(key) != 40 or key[:8] != bytes(8):
                raise ValueError("Unsupported account ledger key")
            rows.append({
                "address": StrKey.encode_ed25519_public_key(key[8:]),
                "kind": "created" if change.change_type == 0 else "removed",
                "scope": stream.scope,
                "transaction_index": pos,
                "operation_index": stream.operation_index,
                "upgrade_index": stream.upgrade_index,
                "stream_index": stream.stream_index,
                "change_index": change.change_index,
            })
    return {"account_lifecycle": rows}
