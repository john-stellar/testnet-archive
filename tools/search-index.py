#!/usr/bin/env python3
"""Export a searchable index of one byte-checked, sequence-checked Galexie batch."""

import argparse
import json
from pathlib import Path

from stellar_sdk import StrKey, xdr

import testnet_backref as backref
from testnet_archive import DEFAULT_DECODED_LIMIT, verify_sequences

SCHEMA = "stellar-testnet-search-v1"


def ledger_addresses(record):
    """Collect typed public account and contract references, never arbitrary hashes."""
    accounts, contracts = set(), set()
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
                accounts.add(StrKey.encode_ed25519_public_key(value.med25519.ed25519.uint256))
        elif isinstance(value, xdr.SCAddress):
            if value.type == xdr.SCAddressType.SC_ADDRESS_TYPE_CONTRACT:
                contracts.add(StrKey.encode_contract(value.to_xdr_bytes()[-32:]))
        elif type(value).__name__ == "ContractID":
            contracts.add(StrKey.encode_contract(value.to_xdr_bytes()))
        if hasattr(value, "__dict__"):
            pending.extend(vars(value).values())
    return {"account_addresses": sorted(accounts), "contract_addresses": sorted(contracts)}


def ledger_entry(record):
    arm = {0: record.v0, 1: record.v1, 2: record.v2}.get(record.v)
    if arm is None:
        raise ValueError("unsupported LedgerCloseMeta version")
    return {
        "sequence": arm.ledger_header.header.ledger_seq.uint32,
        **ledger_addresses(record),
        "transaction_hashes": [
            tx.result.transaction_hash.hash.hex() for tx in arm.tx_processing
        ],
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
        "artifact_sha256": metadata["artifact_sha256"],
        "source_uri": metadata["source_uri"],
        "ledgers": ledgers,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--max-decoded-bytes", type=int, default=DEFAULT_DECODED_LIMIT)
    args = parser.parse_args()
    try:
        index = build_index(args.artifact, args.manifest, args.max_decoded_bytes)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"error: {exc}\n")
    print(json.dumps(index, separators=(",", ":")))


if __name__ == "__main__":
    main()
