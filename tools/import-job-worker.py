#!/usr/bin/env python3
"""Run one queued historical import using the existing immutable collector."""

import argparse
import importlib.util
import json
import os
from pathlib import Path

import testnet_archive as archive
from import_jobs import JobStore, run_next

# Reuse the existing bulk collector's validation rather than trusting a
# destination that may have been published before a worker interruption.
spec = importlib.util.spec_from_file_location(
    "bulk_download", Path(__file__).with_name("bulk-download.py"))
bulk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bulk)


def collect_object(root, obj, max_bytes, max_decoded_bytes, opener=archive.request):
    reset, key, size = obj["reset_date"], obj["object_key"], obj["size_bytes"]
    prefix = archive.PREFIX + reset + "/"
    if not key.startswith(prefix) or not 0 < size <= max_bytes:
        raise ValueError("Invalid source object or size limit exceeded")
    relative = key[len(prefix):]
    _, first, last = archive.object_key(reset, relative)
    if (first, last) != (obj["first_ledger"], obj["last_ledger"]):
        raise ValueError("Source object bounds changed")
    location = archive.backup_path(reset, relative)
    parent = archive.safe_directory(root, location.parent.parts)
    folder = parent / location.name
    if os.path.lexists(folder):
        bulk.verify_existing(root, folder, reset, relative, size, max_decoded_bytes)
        return

    def checked_open(url):
        response = opener(url)
        try:
            if archive.response_length(response, max_bytes) != size:
                raise ValueError("Response size differs from queued inventory")
            return response
        except BaseException:
            response.close()
            raise

    archive.collect(reset, relative, root, max_bytes, checked_open,
                    max_decoded_bytes=max_decoded_bytes)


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
