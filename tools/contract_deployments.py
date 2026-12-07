"""Record created contract instances, excluding restorations and failed effects."""

from collections import Counter

from stellar_sdk import StrKey, xdr

from ledger_changes import extract_ledger_changes


def indexed_contract_deployments(record, arm):
    """Use complete operation change vectors, not the bounded mutation preview."""
    hashes = [p.result.transaction_hash.hash for p in arm.tx_processing]
    counts = Counter(hashes)
    success = (xdr.TransactionResultCode.txSUCCESS,
               xdr.TransactionResultCode.txFEE_BUMP_INNER_SUCCESS)
    rows = {digest.hex(): [] for digest in hashes if counts[digest] == 1}
    for stream in extract_ledger_changes(record):
        pos = stream.transaction_index
        if stream.scope != "operation" or counts[hashes[pos]] != 1:
            continue
        if arm.tx_processing[pos].result.result.result.code not in success:
            continue
        for change in stream.changes:
            if change.change_type != 0:  # Created, not restored or updated.
                continue
            key = xdr.LedgerKey.from_xdr_bytes(change.ledger_key_xdr)
            if key.type != xdr.LedgerEntryType.CONTRACT_DATA:
                continue
            data = key.contract_data
            if (data.contract.type != xdr.SCAddressType.SC_ADDRESS_TYPE_CONTRACT or
                    data.key.type != xdr.SCValType.SCV_LEDGER_KEY_CONTRACT_INSTANCE or
                    data.durability != xdr.ContractDataDurability.PERSISTENT):
                continue
            original = xdr.LedgerEntryChange.from_xdr_bytes(change.change_xdr)
            entry = original.created
            value = entry.data.contract_data.val
            # The instance executable is recorded evidence, including nested
            # deployments whose submitted host function is not a create arm.
            executable = value.instance.executable
            metadata = {
                "executable_type": executable.type.name,
                "wasm_sha256": (executable.wasm_hash.to_xdr_bytes().hex()
                                if executable.type.name == "CONTRACT_EXECUTABLE_WASM"
                                else None),
                "last_modified_ledger": entry.last_modified_ledger_seq.uint32,
            }
            rows[hashes[pos].hex()].append({
                "address": StrKey.encode_contract(data.contract.to_xdr_bytes()[-32:]),
                "operation_index": stream.operation_index,
                "change_index": change.change_index,
                "metadata": metadata,
            })
    return {"transaction_contract_deployments": rows} if rows else {}
