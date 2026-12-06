#!/usr/bin/env python3
"""Run one queued historical import using the existing immutable collector."""

import argparse
import json
from pathlib import Path

import testnet_archive as archive
from collection_ingestion import collect_object
from import_jobs import JobStore, run_next


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--max-bytes", type=int, default=1024**3)
    parser.add_argument("--max-decoded-bytes", type=int, default=archive.DEFAULT_DECODED_LIMIT)
    args = parser.parse_args(argv)
    if args.max_bytes <= 0 or args.max_decoded_bytes < 12:
        parser.error("Invalid object size limits")
    root = args.archive.resolve()
    try:
        result = run_next(JobStore(args.database), lambda obj: collect_object(
            root, obj, args.max_bytes, args.max_decoded_bytes))
    except (OSError, ValueError) as error:
        parser.exit(1, "Import worker unavailable or already running\n")
    print(json.dumps(result))
    return int(result is not None and result["state"] == "failed")


if __name__ == "__main__":
    raise SystemExit(main())
