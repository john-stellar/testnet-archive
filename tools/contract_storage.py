"""Project contract-owned storage mutations from complete recorded change vectors."""

from collections import Counter

from stellar_sdk import StrKey, xdr

from ledger_changes import extract_ledger_changes


def indexed_contract_storage(record, arm):
    hashes = [p.result.transaction_hash.hash for p in arm.tx_processing]
    counts = Counter(hashes)
    rows = {digest.hex(): [] for digest in hashes if counts[digest] == 1}
    success = (xdr.TransactionResultCode.txSUCCESS,
               xdr.TransactionResultCode.txFEE_BUMP_INNER_SUCCESS)
    for stream in extract_ledger_changes(record):
        pos = stream.transaction_index
        if pos is None or counts[hashes[pos]] != 1:
            continue
        if (stream.scope == "operation" and
                arm.tx_processing[pos].result.result.result.code not in success):
            continue
        for change in stream.changes:
            if change.change_type not in (0, 1, 2, 4):
                continue
            key = xdr.LedgerKey.from_xdr_bytes(change.ledger_key_xdr)
            if key.type != xdr.LedgerEntryType.CONTRACT_DATA:
                continue
            data = key.contract_data
            if data.contract.type != xdr.SCAddressType.SC_ADDRESS_TYPE_CONTRACT:
                continue
            value = None
            if change.change_type != 2:
                original = xdr.LedgerEntryChange.from_xdr_bytes(change.change_xdr)
                entry = getattr(original, {0: "created", 1: "updated", 4: "restored"}[change.change_type])
                value = entry.data.contract_data.val.to_xdr_bytes().hex()
            rows[hashes[pos].hex()].append({
                "address": StrKey.encode_contract(data.contract.to_xdr_bytes()[-32:]),
                "scope": stream.scope,
                "operation_index": stream.operation_index,
                "stream_index": stream.stream_index,
                "change_index": change.change_index,
                "change_type": change.change_type,
                "durability": int(data.durability),
                "key_xdr": data.key.to_xdr_bytes().hex(),
                "value_xdr": value,
            })
    return {"transaction_contract_storage": rows} if rows else {}
