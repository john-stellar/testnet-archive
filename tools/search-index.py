#!/usr/bin/env python3
"""Export a searchable index of one byte-checked, sequence-checked Galexie batch."""

import argparse
import json
from pathlib import Path

import testnet_backref as backref
from testnet_archive import DEFAULT_DECODED_LIMIT, verify_sequences

SCHEMA = "stellar-testnet-search-v1"


def ledger_entry(record):
    arm = {0: record.v0, 1: record.v1, 2: record.v2}.get(record.v)
    if arm is None:
        raise ValueError("unsupported LedgerCloseMeta version")
    return {
        "sequence": arm.ledger_header.header.ledger_seq.uint32,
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
