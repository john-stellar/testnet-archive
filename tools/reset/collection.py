#!/usr/bin/env python3
"""Poll the public Testnet reset prefixes and retain history in a local archive."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import json
import sys
from pathlib import Path

import testnet_archive as galexie
from reset_ingestion import ERRORS, SCHEMA, STATE, load_state, poll, save_state, saved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--max-batches", type=int, default=100,
                        help="Maximum download attempts per poll")
    parser.add_argument("--max-bytes", type=int, default=1024**3)
    parser.add_argument("--max-decoded-bytes", type=int, default=galexie.DEFAULT_DECODED_LIMIT)
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--authorize-reset", action="append", default=[], metavar="YYYY-MM-DD",
                        help="Permit collection for this exact reset; repeat for additional resets")
    args = parser.parse_args()
    try:
        report = poll(args.archive, max_batches=args.max_batches, max_bytes=args.max_bytes,
                      max_decoded_bytes=args.max_decoded_bytes, attempts=args.attempts,
                      authorized_resets=args.authorize_reset)
        print(json.dumps(report, indent=2))
        return 1 if report["failed"] else 0
    except ERRORS as exc:
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
