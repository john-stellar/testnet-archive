"""Project actual account configuration mutations from ledger-entry metadata."""

from collections import Counter

from stellar_sdk import StrKey, xdr

from ledger_changes import extract_ledger_changes
from operation_configuration import opaque_hex


def configuration(entry):
    thresholds = entry.thresholds.to_xdr_bytes()
    return {
        "flags": entry.flags.uint32,
        "master_weight": thresholds[0],
        "low_threshold": thresholds[1],
        "med_threshold": thresholds[2],
        "high_threshold": thresholds[3],
        "home_domain_hex": opaque_hex(entry.home_domain),
        "inflation_destination": (
            None if entry.inflation_dest is None else
            StrKey.encode_ed25519_public_key(entry.inflation_dest.to_xdr_bytes()[-32:])
        ),
        "signers": sorted(
            [{"key_xdr": signer.key.to_xdr_bytes().hex(), "weight": signer.weight.uint32}
             for signer in entry.signers], key=lambda signer: signer["key_xdr"]),
    }


def indexed_account_configuration_changes(record, arm):
    """Only compare images of the same account in the same recorded stream.

    An update without a prior image is explicitly unknown, not proof of a
    configuration change. Creation and deletion belong to account lifecycle.
    Ignore ordinary balance, sequence, and sponsorship-only updates.
    """
    hashes = [p.result.transaction_hash.hash for p in arm.tx_processing]
    counts = Counter(hashes)
    success = (xdr.TransactionResultCode.txSUCCESS,
               xdr.TransactionResultCode.txFEE_BUMP_INNER_SUCCESS)
    rows = []
    for stream in extract_ledger_changes(record):
        pos = stream.transaction_index
        if pos is not None and counts[hashes[pos]] != 1:
            continue
        if (stream.scope == "operation" and
                arm.tx_processing[pos].result.result.result.code not in success):
            continue
        prior = {}
        for change in stream.changes:
            key = change.ledger_key_xdr
            if key[:4] != bytes(4):
                continue
            kind = change.change_type
            if kind == 2:
                prior.pop(key, None)
                continue
            original = xdr.LedgerEntryChange.from_xdr_bytes(change.change_xdr)
            entry = getattr(original, {0: "created", 1: "updated", 3: "state",
                                       4: "restored"}[kind])
            after = configuration(entry.data.account)
            before = prior.get(key)
            prior[key] = after
            if kind != 1 or before == after:
                continue
            rows.append({
                "address": StrKey.encode_ed25519_public_key(key[-32:]),
                "transaction_hash": None if pos is None else hashes[pos].hex(),
                "scope": stream.scope,
                "stream_index": stream.stream_index,
                "operation_index": stream.operation_index,
                "change_index": change.change_index,
                "before": before,
                "after": after,
            })
    return {"account_configuration_changes": rows}
