#!/usr/bin/env python3
"""Identify missing ledger ranges in public Testnet listings, by reset."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import http.client
import json
import sys
import xml.etree.ElementTree as ET

from datalake_discovery import list_page, iter_entries, missing_ranges, discover_gaps


def entries(reset, *, page_size=1000, attempts=3, page_loader=list_page):
    """Compatibility adapter for the former CLI pagination helper."""
    return iter_entries(reset, limit=page_size, attempts=attempts, page_loader=page_loader)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reset", help="Inspect one reset date (default: all listed resets)")
    parser.add_argument("--last-ledger", type=int,
                        help="Independently known final ledger; requires --reset")
    parser.add_argument("--page-size", type=int, choices=range(1, 1001), default=1000,
                        metavar="1..1000")
    parser.add_argument("--attempts", type=int, default=3)
    args = parser.parse_args()
    try:
        report = discover_gaps(args.reset, expected_last=args.last_ledger,
                               page_size=args.page_size, attempts=args.attempts)
        print(json.dumps(report, indent=2))
        return 0
    except (OSError, ValueError, TypeError, ET.ParseError, http.client.HTTPException) as exc:
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
