#!/usr/bin/env python3
"""Produce a public coverage snapshot from byte- and sequence-checked archive batches."""

import argparse
import json
from pathlib import Path

from testnet_archive import audit, DEFAULT_DECODED_LIMIT


def build_coverage(root, max_decoded_bytes=DEFAULT_DECODED_LIMIT):
    report = audit(root, verify_ledger_sequences=True,
                   max_decoded_bytes=max_decoded_bytes)
    if report["failed"]:
        raise ValueError("archive audit failed; refusing to publish incomplete coverage")
    return {
        "schema": "stellar-testnet-archive-coverage-v1",
        "resets": [
            {"reset_date": date, "ranges": summary["ranges"]}
            for date, summary in report["resets"].items()
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--max-decoded-bytes", type=int, default=DEFAULT_DECODED_LIMIT)
    args = parser.parse_args()
    try:
        snapshot = build_coverage(args.archive, args.max_decoded_bytes)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"error: {exc}\n")
    print(json.dumps(snapshot, indent=2))


if __name__ == "__main__":
    main()
