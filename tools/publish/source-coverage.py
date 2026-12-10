#!/usr/bin/env python3
"""Export compact reset-specific public Galexie coverage, without downloading batches."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import datetime as dt
import http.client
import json
import xml.etree.ElementTree as ET

from testnet_archive import inventory


def build_source_coverage(**options):
    report = inventory(**options)
    return {
        "schema": "stellar-testnet-source-coverage-v1",
        "observed_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "resets": [{"reset_date": date, "ranges": row["ranges"]}
                   for date, row in sorted(report["resets"].items())],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=1000, help="S3 listing page size")
    parser.add_argument("--attempts", type=int, default=3)
    args = parser.parse_args()
    try:
        snapshot = build_source_coverage(limit=args.limit, attempts=args.attempts)
    except (OSError, ValueError, ET.ParseError, http.client.HTTPException) as exc:
        parser.exit(1, f"error: {exc}\n")
    print(json.dumps(snapshot, indent=2))


if __name__ == "__main__":
    main()
