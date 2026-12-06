#!/usr/bin/env python3
"""Export a searchable index of one byte-checked, sequence-checked Galexie batch."""

import argparse
import datetime as dt
import json
from pathlib import Path

from stellar_sdk import StrKey, xdr

import testnet_backref as backref
from ledger_order import _envelopes, envelope_hash
from testnet_archive import DEFAULT_DECODED_LIMIT, verify_sequences

SCHEMA = "stellar-testnet-search-v1"


def ledger_addresses(record):
    """Collect typed public account and contract references, never arbitrary hashes."""
    accounts, muxed_accounts, contracts = set(), set(), set()

    def add_muxed(payload):
        # XDR stores the uint64 ID before the Ed25519 key; StrKey reverses
        # those fields. Keep all eight ID bytes, including zero.
        key, muxed_id = payload[8:], payload[:8]
        accounts.add(StrKey.encode_ed25519_public_key(key))
        muxed_accounts.add(StrKey.encode_med25519_public_key(key + muxed_id))

    pending = [record]
    while pending:
        value = pending.pop()
        if isinstance(value, (list, tuple)):
            pending.extend(value)
            continue
        if not type(value).__module__.startswith("stellar_sdk.xdr."):
            continue
        if isinstance(value, xdr.PublicKey):
            accounts.add(StrKey.encode_ed25519_public_key(value.ed25519.uint256))
        elif isinstance(value, xdr.MuxedAccount):
            if value.ed25519 is not None:
                accounts.add(StrKey.encode_ed25519_public_key(value.ed25519.uint256))
            elif value.med25519 is not None:
                add_muxed(value.med25519.to_xdr_bytes())
        elif isinstance(value, xdr.SCAddress):
            if value.type == xdr.SCAddressType.SC_ADDRESS_TYPE_CONTRACT:
                contracts.add(StrKey.encode_contract(value.to_xdr_bytes()[-32:]))
            elif value.type.name == "SC_ADDRESS_TYPE_MUXED_ACCOUNT":
                add_muxed(value.to_xdr_bytes()[4:])
        elif type(value).__name__ == "ContractID":
            contracts.add(StrKey.encode_contract(value.to_xdr_bytes()))
        if hasattr(value, "__dict__"):
            pending.extend(vars(value).values())
    return {"account_addresses": sorted(accounts),
            "muxed_account_addresses": sorted(muxed_accounts),
            "contract_addresses": sorted(contracts)}


def transaction_source(envelope):
    """Read the sequence-bearing source, not the fee sponsor of a fee bump."""
    kind = envelope.type
    if kind == xdr.EnvelopeType.ENVELOPE_TYPE_TX_V0:
        tx = envelope.v0.tx
        source = StrKey.encode_ed25519_public_key(tx.source_account_ed25519.uint256)
    else:
        if kind == xdr.EnvelopeType.ENVELOPE_TYPE_TX:
            tx = envelope.v1.tx
        elif kind == xdr.EnvelopeType.ENVELOPE_TYPE_TX_FEE_BUMP:
            tx = envelope.fee_bump.tx.inner_tx.v1.tx
        else:
            raise ValueError("Unsupported transaction envelope")
        account = tx.source_account
        if account.ed25519 is not None:
            source = StrKey.encode_ed25519_public_key(account.ed25519.uint256)
        else:
            raw = account.med25519.to_xdr_bytes()
            source = StrKey.encode_med25519_public_key(raw[8:] + raw[:8])
    return {"source_account": source,
            "sequence_number": str(int.from_bytes(tx.seq_num.to_xdr_bytes(), "big", signed=True))}


def ledger_entry(record):
    arm = {0: record.v0, 1: record.v1, 2: record.v2}.get(record.v)
    if arm is None:
        raise ValueError("unsupported LedgerCloseMeta version")
    header = arm.ledger_header.header
    hashes = [tx.result.transaction_hash.hash.hex() for tx in arm.tx_processing]
    # Transaction-set traversal is not application order. Match recorded hashes.
    recorded = set(hashes)
    sources = {}
    for envelope in _envelopes(record, arm):
        digest = envelope_hash(envelope).hex()
        if digest not in recorded:
            continue
        if digest in sources:
            raise ValueError("Duplicate transaction envelope hash")
        sources[digest] = transaction_source(envelope)
    return {
        "sequence": header.ledger_seq.uint32,
        "tx_set_hash": header.scp_value.tx_set_hash.hash.hex(),
        "tx_set_result_hash": header.tx_set_result_hash.hash.hex(),
        "base_fee": header.base_fee.uint32,
        "base_reserve": header.base_reserve.uint32,
        "max_tx_set_size": header.max_tx_set_size.uint32,
        **ledger_addresses(record),
        "transaction_hashes": hashes,
        **({"transaction_sources": sources} if sources else {}),
    }


def build_index(artifact, manifest, max_decoded_bytes=DEFAULT_DECODED_LIMIT):
    metadata = backref.verify(artifact, manifest)
    bounds = metadata["ledger_range"]
    ledgers = []
    verify_sequences(artifact, bounds["first"], bounds["last"], max_decoded_bytes,
                     on_record=lambda record: ledgers.append(ledger_entry(record)))
    return {
        "schema": SCHEMA,
        "reset_date": metadata["reset_date"],
        "captured_at_utc": metadata["captured_at_utc"],
        "artifact_sha256": metadata["artifact_sha256"],
        "source_uri": metadata["source_uri"],
        "ledgers": ledgers,
    }


def recent_feed(indexes):
    """Select bounded public activity from byte- and sequence-checked indexes."""
    def capture_time(index):
        return dt.datetime.fromisoformat(index["captured_at_utc"].replace("Z", "+00:00"))

    ledgers, transactions = [], []
    seen = {}
    for index in sorted(indexes, key=lambda item: (capture_time(item), item["reset_date"],
                                                   item["ledgers"][-1]["sequence"]), reverse=True):
        captured = capture_time(index).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        for ledger in reversed(index["ledgers"]):
            key = (index["reset_date"], ledger["sequence"])
            hashes = tuple(ledger["transaction_hashes"])
            if key in seen:
                if seen[key] != hashes:
                    raise ValueError("conflicting transaction hashes for a reset-qualified ledger")
                continue
            seen[key] = hashes
            row = {"reset_date": key[0], "sequence": key[1], "captured_at_utc": captured}
            if len(ledgers) < 10:
                ledgers.append({**row, "transaction_count": len(hashes)})
            for digest in dict.fromkeys(hashes):
                if len(transactions) < 10:
                    transactions.append({**row, "hash": digest})
    return {"schema": "stellar-testnet-recent-imports-v1",
            "ledgers": ledgers, "transactions": transactions}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("additional", type=Path, nargs="*", help="Additional artifact/manifest pairs in recent mode")
    parser.add_argument("--recent", action="store_true", help="Export bounded recent activity instead of one search index")
    parser.add_argument("--max-decoded-bytes", type=int, default=DEFAULT_DECODED_LIMIT)
    args = parser.parse_args()
    try:
        if args.additional and (not args.recent or len(args.additional) % 2):
            raise ValueError("additional paths must be artifact/manifest pairs in --recent mode")
        paths = [args.artifact, args.manifest, *args.additional]
        indexes = [build_index(artifact, manifest, args.max_decoded_bytes)
                   for artifact, manifest in zip(paths[::2], paths[1::2])]
        index = recent_feed(indexes) if args.recent else indexes[0]
    except (OSError, ValueError) as exc:
        parser.exit(1, f"error: {exc}\n")
    print(json.dumps(index, separators=(",", ":")))


if __name__ == "__main__":
    main()
