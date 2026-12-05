#!/usr/bin/env python3
"""Estimate compressed Testnet archive storage from public object listings."""

import argparse
from datetime import datetime, timezone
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


def estimate(page_reader, *, attempts=3):
    started = datetime.now(timezone.utc).isoformat()
    resets = []
    for row in entries(page_reader, attempts=attempts):
        reset = row["reset_date"]
        count = total = 0
        for batch in entries(page_reader, reset, attempts=attempts):
            size = batch["size_bytes"]
            if type(size) is not int or size <= 0:
                raise ValueError("invalid listed object size")
            total += size
            count += 1
        resets.append({"reset_date": reset, "object_count": count,
                       "compressed_bytes": total})
    return {
        "started_at_utc": started,
        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
        "resets": sorted(resets, key=lambda row: row["reset_date"]),
        "total_objects": sum(row["object_count"] for row in resets),
        "total_compressed_bytes": sum(row["compressed_bytes"] for row in resets),
        "scope": "Listed compressed Galexie batch objects only; excludes missing history, "
                 "manifests, filesystem overhead, and decoded data. Not an atomic snapshot.",
    }


def main():
    from testnet_archive import list_page

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--attempts", type=int, choices=range(1, 9), default=3)
    args = parser.parse_args()
    try:
        report = estimate(list_page, attempts=args.attempts)
    except (OSError, ValueError, TypeError, ET.ParseError, http.client.HTTPException) as exc:
        parser.exit(1, f"error: {exc}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    sys.exit(main())
