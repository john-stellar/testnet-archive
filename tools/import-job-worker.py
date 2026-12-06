#!/usr/bin/env python3
"""Run one queued historical import using the existing immutable collector."""

import argparse
import json
import sqlite3
from pathlib import Path

import testnet_archive as archive
from collection_ingestion import collect_object
from import_jobs import JobStore, run_next
from worker_registry import WorkerSession


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--max-bytes", type=int, default=1024**3)
    parser.add_argument("--max-decoded-bytes", type=int, default=archive.DEFAULT_DECODED_LIMIT)
    parser.add_argument("--heartbeat-seconds", type=int, default=10)
    args = parser.parse_args(argv)
    if not 1 <= args.heartbeat_seconds <= 300:
        parser.error("Heartbeat interval must be between 1 and 300 seconds")
    if args.max_bytes <= 0 or args.max_decoded_bytes < 12:
        parser.error("Invalid object size limits")
    root = args.archive.resolve()
    try:
        store = JobStore(args.database)
        with WorkerSession(store, args.heartbeat_seconds):
            result = run_next(store, lambda obj: collect_object(
                root, obj, args.max_bytes, args.max_decoded_bytes))
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        parser.exit(1, "Import worker unavailable or already running\n")
    print(json.dumps(result))
    return int(result is not None and result["state"] == "failed")


if __name__ == "__main__":
    raise SystemExit(main())
