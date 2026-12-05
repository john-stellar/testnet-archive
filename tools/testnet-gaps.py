#!/usr/bin/env python3
"""Identify missing ledger ranges in public Testnet listings, by reset."""

import argparse
import http.client
import json
import sys
import xml.etree.ElementTree as ET

from testnet_archive import coverage, list_page
from testnet_backref import validate_bounds, validate_reset_date


def entries(reset, *, page_size=1000, attempts=3, page_loader=list_page):
    """Consume every page; reject repeated tokens or duplicate identities."""
    token = None
    tokens = set()
    identities = set()
    identity = "key" if reset is not None else "reset_date"
    while True:
        page = page_loader(reset, token, page_size, attempts=attempts)
        for entry in page["entries"]:
            key = entry[identity]
            if key in identities:
                raise ValueError("duplicate entry across listing pages: " + key)
            identities.add(key)
            yield entry
        token = page["next_token"]
        if token is None:
            return
        if not token or token in tokens:
            raise ValueError("invalid or repeated listing continuation token")
        tokens.add(token)


def missing_ranges(ranges, expected_last=None):
    """Find missing inclusive intervals from ledger 2 through the known end.

    Without an independently supplied end, the highest listed ledger is only
    an observed upper bound, not proof of the end of a reset.
    """
    if expected_last is not None:
        validate_bounds(2, expected_last)
    bounds = []
    for first, last in ranges:
        validate_bounds(first, last)
        bounds.append((first, last))
    merged = coverage(bounds)
    observed = merged["ranges"]
    observed_last = observed[-1][1] if observed else None
    if expected_last is not None and observed_last is not None and observed_last > expected_last:
        raise ValueError("listed ledger exceeds expected last ledger")
    end = expected_last if expected_last is not None else observed_last
    missing = []
    cursor = 2
    for first, last in observed:
        if cursor < first:
            missing.append([cursor, first - 1])
        cursor = last + 1
    if end is not None and cursor <= end:
        missing.append([cursor, end])
    return {
        "listed_ranges": observed,
        "observed_last": observed_last,
        "expected_last": expected_last,
        "assessed_through": end,
        "missing_ranges": missing,
        "missing_ledger_count": sum(last - first + 1 for first, last in missing),
        "tail_unknown": expected_last is None,
    }


def discover_gaps(reset=None, *, expected_last=None, page_size=1000, attempts=3,
                  page_loader=list_page):
    if reset is not None:
        validate_reset_date(reset)
    if expected_last is not None:
        if reset is None:
            raise ValueError("an expected last ledger requires a specific reset")
        validate_bounds(2, expected_last)
    options = dict(page_size=page_size, attempts=attempts, page_loader=page_loader)
    resets = [reset] if reset is not None else sorted(
        entry["reset_date"] for entry in entries(None, **options))
    reports = {}
    for date in resets:
        reports[date] = missing_ranges(
            ((entry["first"], entry["last"]) for entry in entries(date, **options)),
            expected_last)
    return {
        "scope": "Public Galexie object-key listings only; not decoded or consensus-verified. "
                 "Missing ranges are unlisted within assessed bounds, not proof of irrecoverability.",
        "resets": reports,
    }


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
