#!/usr/bin/env python3
"""Run bounded collection or a full integrity audit on a persistent Linux host."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[1]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import fcntl
import json
from pathlib import Path

import testnet_archive as archive
from collection_ingestion import collect_missing


def run(args):
    root = args.archive
    root.mkdir(parents=True, exist_ok=True)
    # Both scheduled modes share the lock. The kernel releases it on exit,
    # including a crash; individual collection reservations remain unchanged.
    with (root / ".scheduled.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.mode == "collect":
            report = collect_missing(root, args.max_batches, args.max_bytes,
                                     args.max_decoded_bytes,
                                     resets=getattr(args, "resets", None),
                                     authorized_resets=getattr(args, "authorize_reset", ()))
            print(json.dumps(report, indent=2))
            return 0
        report = archive.audit(root, verify_hash_chain=True,
                               max_decoded_bytes=args.max_decoded_bytes)
        print(json.dumps(report, indent=2))
        return 1 if report["failed"] or not report["results"] else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("collect", "audit"))
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--reset", dest="resets", action="append",
                        help="Collect only this reset date (YYYY-MM-DD); repeat to select multiple")
    parser.add_argument("--max-batches", type=int, default=100)
    parser.add_argument("--max-bytes", type=int, default=1024**3)
    parser.add_argument("--max-decoded-bytes", type=int, default=archive.DEFAULT_DECODED_LIMIT)
    parser.add_argument("--authorize-reset", action="append", default=[], metavar="YYYY-MM-DD",
                        help="Permit collection for this exact reset; repeat for additional resets")
    args = parser.parse_args()
    if min(args.max_batches, args.max_bytes, args.max_decoded_bytes) < 1:
        parser.error("limits must be positive")
    if args.resets is not None:
        if args.mode != "collect":
            parser.error("--reset is only valid for collection")
        try:
            for date in args.resets:
                archive.backref.validate_reset_date(date)
        except ValueError as exc:
            parser.error(str(exc))
    if args.authorize_reset:
        if args.mode != "collect":
            parser.error("--authorize-reset is only valid for collection")
        try:
            for date in args.authorize_reset:
                archive.backref.validate_reset_date(date)
        except ValueError as exc:
            parser.error(str(exc))
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
