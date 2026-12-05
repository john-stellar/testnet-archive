#!/usr/bin/env python3
"""Estimate compressed Testnet archive storage from public object listings."""

import argparse
from datetime import date, datetime, timezone
import http.client
import json
import sys
import xml.etree.ElementTree as ET


def entries(page_reader, reset=None, *, attempts=3):
    """Read all pages; fail rather than silently return a partial total."""
    token = None
    seen_tokens = set()
    seen_keys = set()
    identity = "reset_date" if reset is None else "key"
    while True:
        page = page_reader(reset, token, 1000, attempts=attempts)
        for entry in page["entries"]:
            key = entry[identity]
            if key in seen_keys:
                raise ValueError(f"duplicate listed {identity}: {key}")
            seen_keys.add(key)
            yield entry
        token = page["next_token"]
        if not token:
            return
        if token in seen_tokens:
            raise ValueError("listing repeated a continuation token")
        seen_tokens.add(token)


def validate_selection(reset, first, last):
    if reset is not None:
        if not isinstance(reset, str) or date.fromisoformat(reset).isoformat() != reset:
            raise ValueError("reset date must be YYYY-MM-DD")
    if first is None and last is None:
        return
    if reset is None:
        raise ValueError("a ledger range requires a reset date")
    if (type(first) is not int or type(last) is not int
            or not 2 <= first <= last <= 2**32 - 1):
        raise ValueError("range must specify both inclusive ledger bounds (2–4294967295)")


def missing_ranges(first, last, ranges):
    """Find uncovered intervals without iterating through individual ledgers."""
    cursor = first
    gaps = []
    for low, high in sorted(ranges):
        if low > cursor:
            gaps.append([cursor, low - 1])
        cursor = max(cursor, high + 1)
    if cursor <= last:
        gaps.append([cursor, last])
    return gaps


def estimate(page_reader, *, attempts=3, reset=None, first=None, last=None):
    validate_selection(reset, first, last)
    started = datetime.now(timezone.utc).isoformat()
    resets = []
    dates = [row["reset_date"] for row in entries(page_reader, attempts=attempts)]
    if reset is not None and reset not in dates:
        raise ValueError("reset date was not found in the public listing")
    selected = dates if reset is None else [reset]
    for reset_date in selected:
        count = total = 0
        ranges = []
        for batch in entries(page_reader, reset_date, attempts=attempts):
            size = batch["size_bytes"]
            if type(size) is not int or size <= 0:
                raise ValueError("invalid listed object size")
            if first is not None:
                low, high = batch.get("first"), batch.get("last")
                if (type(low) is not int or type(high) is not int
                        or not 2 <= low <= high <= 2**32 - 1):
                    raise ValueError("invalid listed ledger bounds")
                if high < first or low > last:
                    continue
                ranges.append((max(low, first), min(high, last)))
            total += size
            count += 1
        result = {"reset_date": reset_date, "object_count": count,
                  "compressed_bytes": total}
        if first is not None:
            gaps = missing_ranges(first, last, ranges)
            result.update(requested_range={"first": first, "last": last},
                          missing_ranges=gaps,
                          listed_ledger_count=last - first + 1 -
                          sum(high - low + 1 for low, high in gaps))
        resets.append(result)
    return {
        "started_at_utc": started,
        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
        "resets": sorted(resets, key=lambda row: row["reset_date"]),
        "total_objects": sum(row["object_count"] for row in resets),
        "total_compressed_bytes": sum(row["compressed_bytes"] for row in resets),
        "scope": "Listed compressed Galexie batch objects only; excludes missing history, "
                 "manifests, filesystem overhead, and decoded data. Not an atomic snapshot."
                 + (" Selected ranges count full intersecting objects, not prorated bytes."
                    if first is not None else ""),
    }


def main():
    from testnet_archive import list_page

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--attempts", type=int, choices=range(1, 9), default=3)
    parser.add_argument("--reset", help="Only estimate this discovered reset (YYYY-MM-DD)")
    parser.add_argument("--first", type=int, help="First selected ledger (inclusive; requires --reset)")
    parser.add_argument("--last", type=int, help="Last selected ledger (inclusive; requires --reset)")
    args = parser.parse_args()
    try:
        report = estimate(list_page, attempts=args.attempts, reset=args.reset,
                          first=args.first, last=args.last)
    except (OSError, ValueError, TypeError, ET.ParseError, http.client.HTTPException) as exc:
        parser.exit(1, f"error: {exc}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    sys.exit(main())
