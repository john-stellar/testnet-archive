"""Project recorded transaction mutations, not prior-state or attempted effects."""

from collections import Counter
from hashlib import sha256

from stellar_sdk import xdr

from ledger_changes import extract_ledger_changes

MAX_ROWS = 100
MAX_KEY_BYTES = 256


def indexed_transaction_changes(record, arm):
    """Preserve processing identity and original vector positions.

    Match the effective-change projection: failed operation effects, prior
    state images, and ledger upgrades are not transaction mutations.
    Bound the preview while retaining the total and exact key digest.
    """
    hashes = [p.result.transaction_hash.hash for p in arm.tx_processing]
    counts = Counter(hashes)
    details = {digest.hex(): {"count": 0, "rows": []}
               for digest in hashes if counts[digest] == 1}
    success = (xdr.TransactionResultCode.txSUCCESS,
               xdr.TransactionResultCode.txFEE_BUMP_INNER_SUCCESS)
    for stream in extract_ledger_changes(record):
        pos = stream.transaction_index
        if pos is None or counts[hashes[pos]] != 1:
            continue
        if (stream.scope == "operation" and
                arm.tx_processing[pos].result.result.result.code not in success):
            continue
        result = details[hashes[pos].hex()]
        for change in stream.changes:
            if change.change_type not in (0, 1, 2, 4):
                continue
            result["count"] += 1
            if len(result["rows"]) == MAX_ROWS:
                continue
            key = change.ledger_key_xdr
            row = {
                "scope": stream.scope,
                "operation_index": stream.operation_index,
                "stream_index": stream.stream_index,
                "change_index": change.change_index,
                "change_type": change.change_type,
                "key_type": int.from_bytes(key[:4], "big"),
            }
            if len(key) <= MAX_KEY_BYTES:
                row["key_xdr"] = key.hex()
            else:
                row["key_sha256"] = sha256(key).hexdigest()
            result["rows"].append(row)
    return {"transaction_state_changes": details} if details else {}
