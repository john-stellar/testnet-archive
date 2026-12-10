#!/usr/bin/env python3
"""Find newly listed public Testnet batches relative to a complete prior scan."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[1]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import datetime as dt
import http.client
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import testnet_archive as archive
import testnet_backref as backref

from datalake_discovery import (
    SOURCE, snapshot_index as index, utc_timestamp, observation_history,
    changed_fields, discover as discover_batches,
)


def discover(previous=None, *, clock=lambda: dt.datetime.now(dt.timezone.utc), **options):
    return discover_batches(previous, inventory_loader=archive.inventory, clock=clock, **options)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, help="Previous successful discovery report")
    parser.add_argument("--limit", type=int, default=1000, help="S3 page size")
    parser.add_argument("--attempts", type=int, default=3)
    args = parser.parse_args()
    try:
        previous = None
        if args.previous is not None:
            with args.previous.open(encoding="utf-8") as stream:
                report = json.load(stream, object_pairs_hook=backref.unique_keys)
            if not isinstance(report, dict) or not isinstance(report.get("snapshot"), dict):
                raise ValueError("previous report lacks a discovery snapshot")
            previous = report["snapshot"]
        result = discover(previous, limit=args.limit, attempts=args.attempts)
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, TypeError, ET.ParseError, http.client.HTTPException) as exc:
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
