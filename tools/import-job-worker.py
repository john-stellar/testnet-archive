#!/usr/bin/env python3
"""Run one queued historical import using the existing immutable collector."""

import argparse
import json
import os
from pathlib import Path

import testnet_archive as archive
from import_jobs import JobStore, run_next

def collect_object(root, obj, max_bytes, max_decoded_bytes, opener=archive.request):
    reset, key, size = obj["reset_date"], obj["object_key"], obj["size_bytes"]
    prefix = archive.PREFIX + reset + "/"
    if not key.startswith(prefix) or not 0 < size <= max_bytes:
        raise ValueError("Invalid source object or size limit exceeded")
    relative = key[len(prefix):]
    _, first, last = archive.object_key(reset, relative)
    if (first, last) != (obj["first_ledger"], obj["last_ledger"]):
        raise ValueError("Source object bounds changed")
    archive.collect(reset, relative, root, max_bytes, opener,
                    max_decoded_bytes=max_decoded_bytes, recheck_existing=True,
                    expected_size=size)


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
