"""Project observed lifecycle effects without guessing ownership of TTL hashes."""

from collections import Counter
from hashlib import sha256

from stellar_sdk import StrKey, xdr

from ledger_changes import extract_ledger_changes
from ledger_order import _envelopes, envelope_hash


def contract_key(key):
    if key.type != xdr.LedgerEntryType.CONTRACT_DATA:
        return None
    data = key.contract_data
    if data.contract.type != xdr.SCAddressType.SC_ADDRESS_TYPE_CONTRACT:
        return None
    raw = key.to_xdr_bytes()
    return {"address": StrKey.encode_contract(data.contract.to_xdr_bytes()[-32:]),
            "durability": int(data.durability), "key_xdr": raw.hex(),
            "key_hash": sha256(raw).hexdigest()}


def footprint_keys(envelope):
    if envelope.type == xdr.EnvelopeType.ENVELOPE_TYPE_TX:
        tx = envelope.v1.tx
    elif envelope.type == xdr.EnvelopeType.ENVELOPE_TYPE_TX_FEE_BUMP:
        tx = envelope.fee_bump.tx.inner_tx.v1.tx
    else:
        return []
    if tx.ext.v != 1:
        return []
    footprint = tx.ext.soroban_data.resources.footprint
    return [*footprint.read_only, *footprint.read_write]


def indexed_contract_lifecycle(record, arm):
    streams = extract_ledger_changes(record)
    hashes = [p.result.transaction_hash.hash for p in arm.tx_processing]
    counts = Counter(hashes)
    success = (xdr.TransactionResultCode.txSUCCESS,
               xdr.TransactionResultCode.txFEE_BUMP_INNER_SUCCESS)
    evicted = arm.evicted_keys if record.v != 0 else []
    owners = {}

    def remember(key):
        owner = contract_key(key)
        if owner is not None:
            owners[owner["key_hash"]] = owner

    # Keys are identities, not evidence of execution. Match the full
    # LedgerKey XDR digest, never a contract ID or a Wasm hash.
    for stream in streams:
        for change in stream.changes:
            remember(xdr.LedgerKey.from_xdr_bytes(change.ledger_key_xdr))
    for key in evicted:
        remember(key)
    envelopes = {}
    for envelope in _envelopes(record, arm):
        digest = envelope_hash(envelope)
        if counts[digest] == 1:
            envelopes[digest] = None if digest in envelopes else envelope
    for envelope in envelopes.values():
        if envelope is not None:
            for key in footprint_keys(envelope):
                remember(key)

    rows = []
    kinds = {0: "ttl_created", 1: "ttl_updated", 2: "ttl_removed", 4: "ttl_restored"}
    for stream in streams:
        pos = stream.transaction_index
        if pos is not None and counts[hashes[pos]] != 1:
            continue
        if (stream.scope == "operation" and
                arm.tx_processing[pos].result.result.result.code not in success):
            continue
        digest = None if pos is None else hashes[pos].hex()
        prior = {}
        for change in stream.changes:
            key = xdr.LedgerKey.from_xdr_bytes(change.ledger_key_xdr)
            kind = change.change_type
            owner = contract_key(key)
            before = after = None
            if key.type == xdr.LedgerEntryType.TTL:
                key_hash = key.ttl.key_hash.to_xdr_bytes().hex()
                owner = owners.get(key_hash)
                if owner is None:
                    continue
                if kind == 3:
                    original = xdr.LedgerEntryChange.from_xdr_bytes(change.change_xdr)
                    prior[key_hash] = original.state.data.ttl.live_until_ledger_seq.uint32
                    continue
                if kind not in kinds:
                    continue
                before = prior.pop(key_hash, None)
                if kind != 2:
                    original = xdr.LedgerEntryChange.from_xdr_bytes(change.change_xdr)
                    entry = getattr(original, {0: "created", 1: "updated", 4: "restored"}[kind])
                    after = entry.data.ttl.live_until_ledger_seq.uint32
                label = kinds[kind]
            elif owner is not None and kind == 4:
                label = "restored_data"
            else:
                continue
            rows.append({**owner, "kind": label, "transaction_hash": digest,
                         "scope": stream.scope, "stream_index": stream.stream_index,
                         "operation_index": stream.operation_index,
                         "change_index": change.change_index,
                         "before": before, "after": after})
    for position, key in enumerate(evicted):
        owner = contract_key(key)
        if owner is not None:
            kind = "evicted_data"
        elif key.type == xdr.LedgerEntryType.TTL:
            owner = owners.get(key.ttl.key_hash.to_xdr_bytes().hex())
            kind = "evicted_ttl"
        if owner is not None:
            rows.append({**owner, "kind": kind, "transaction_hash": None,
                         "scope": "eviction", "stream_index": None,
                         "operation_index": None, "change_index": position,
                         "before": None, "after": None})
    # V0 has no eviction vector. Keep old classic indexes unchanged if empty.
    return {"contract_lifecycle": rows} if record.v != 0 or rows else {}
