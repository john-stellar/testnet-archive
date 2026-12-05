#!/usr/bin/env python3
"""Find newly listed public Testnet batches relative to a complete prior scan."""

import argparse
import http.client
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import testnet_archive as archive
import testnet_backref as backref

SOURCE = archive.BUCKET + "/" + archive.PREFIX


def index(snapshot):
    """Validate the snapshot and index by reset and exact relative object key."""
    if (not isinstance(snapshot, dict) or snapshot.get("schema_version") != 1
            or snapshot.get("source") != SOURCE
            or not isinstance(snapshot.get("resets"), dict)):
        raise ValueError("invalid discovery snapshot")
    result = {}
    for reset, entries in snapshot["resets"].items():
        backref.validate_reset_date(reset)
        if not isinstance(entries, list):
            raise ValueError("invalid snapshot batch list")
        for entry in entries:
            if not isinstance(entry, dict):
                raise ValueError("invalid snapshot batch")
            key = entry.get("key")
            _, first, last = archive.object_key(reset, key)
            size = entry.get("size_bytes")
            if (type(size) is not int or size <= 0
                    or type(entry.get("first")) is not int
                    or type(entry.get("last")) is not int
                    or (entry["first"], entry["last"]) != (first, last)):
                raise ValueError("invalid snapshot batch metadata")
            identity = (reset, key)
            if identity in result:
                raise ValueError("duplicate snapshot batch")
            result[identity] = dict(reset_date=reset, key=key, first=first,
                                    last=last, size_bytes=size,
                                    **archive.listed_metadata(entry))
    return result


def changed_fields(previous, current):
    """Compare only fields observed on both sides; absent metadata is unknown."""
    return [field for field in ("size_bytes", *archive.LISTED_METADATA)
            if field in previous and field in current and previous[field] != current[field]]


def discover(previous=None, **options):
    """Scan every reset and page; never infer publication from ledger numbers."""
    old = index(previous) if previous is not None else {}
    inventory = archive.inventory(**options)
    snapshot = {
        "schema_version": 1,
        "source": SOURCE,
        "resets": {date: row["batches"] for date, row in inventory["resets"].items()},
    }
    current = index(snapshot)
    changes = []
    for key in sorted(old.keys() & current.keys()):
        fields = changed_fields(old[key], current[key])
        if fields:
            changes.append({"previous": old[key], "current": current[key],
                            "changed_fields": fields})
    return {
        "scope": "Public listing observations only; not downloaded or verified.",
        "initial_scan": previous is None,
        "new_batches": [current[key] for key in sorted(current.keys() - old.keys())],
        "missing_batches": [old[key] for key in sorted(old.keys() - current.keys())],
        "changed_batches": changes,
        "snapshot": snapshot,
    }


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
