"""Project typed account references from uniquely matched transactions."""

from collections import Counter

from stellar_sdk import StrKey

from activity_associations import collect_references
from ledger_order import _envelopes, envelope_hash


def indexed_account_activity(record, arm):
    """Index submitted and recorded references, not proof of authorization.

    A missing hash denotes unavailable or ambiguous metadata; an empty list
    denotes a matched transaction with no references of that address kind.
    """
    hashes = [p.result.transaction_hash.hash for p in arm.tx_processing]
    counts = Counter(hashes)
    positions = {digest: i for i, digest in enumerate(hashes) if counts[digest] == 1}
    envelopes = {}
    for envelope in _envelopes(record, arm):
        digest = envelope_hash(envelope)
        if digest in positions:
            envelopes[digest] = None if digest in envelopes else envelope
    accounts, muxed = {}, {}
    for digest, envelope in envelopes.items():
        if envelope is None:
            continue
        refs = collect_references((envelope, arm.tx_processing[positions[digest]]))
        accounts[digest.hex()] = sorted(StrKey.encode_ed25519_public_key(key)
                                       for key in refs.accounts)
        muxed[digest.hex()] = sorted(StrKey.encode_med25519_public_key(
            key + muxed_id.to_bytes(8, "big")) for key, muxed_id in refs.muxed_accounts)
    if not accounts:
        return {}
    return {"transaction_account_addresses": accounts,
            "transaction_muxed_account_addresses": muxed}
