"""Resolve inclusive reset-qualified ledger selections against a completed scan."""

from contextlib import closing
from datetime import date
import json
from pathlib import Path
import sqlite3
from urllib.parse import parse_qs

RESOLVE_ROUTE = "/admin/imports/resolve"
SOURCE = "https://aws-public-blockchain.s3.amazonaws.com/v1.1/stellar/ledgers/testnet/"
MAX_LEDGER = 2**32 - 1
MAX_RANGES = 100
MAX_OBJECTS = 2000
MAX_QUERY = 32768


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate field")
        result[key] = value
    return result


def normalize_ranges(ranges):
    """Merge adjacent or overlapping ranges only within the same reset."""
    if not isinstance(ranges, list) or not 1 <= len(ranges) <= MAX_RANGES:
        raise ValueError("Select between 1 and 100 ledger ranges.")
    ordered = []
    for row in ranges:
        if not isinstance(row, dict) or set(row) != {"reset_date", "first_ledger", "last_ledger"}:
            raise ValueError("Invalid ledger range fields.")
        reset, first, last = (row["reset_date"], row["first_ledger"], row["last_ledger"])
        if (not isinstance(reset, str) or date.fromisoformat(reset).isoformat() != reset
                or type(first) is not int or type(last) is not int
                or not 2 <= first <= last <= MAX_LEDGER):
            raise ValueError("Invalid reset date or ledger bounds.")
        ordered.append((reset, first, last))
    merged = []
    for reset, first, last in sorted(ordered):
        if merged and merged[-1][0] == reset and first <= merged[-1][2] + 1:
            merged[-1] = (reset, merged[-1][1], max(merged[-1][2], last))
        else:
            merged.append((reset, first, last))
    return merged


def range_row(reset, first, last):
    return {"reset_date": reset, "first_ledger": first, "last_ledger": last}


def parse_selection(query):
    if not query or len(query) > MAX_QUERY:
        raise ValueError("Invalid selection query.")
    params = parse_qs(query, strict_parsing=True, keep_blank_values=True, max_num_fields=1)
    if set(params) != {"ranges"} or len(params["ranges"]) != 1:
        raise ValueError("Expected only the ranges parameter.")
    return normalize_ranges(json.loads(params["ranges"][0], object_pairs_hook=unique_fields))


def resolve_objects(database, ranges):
    """Return all intersecting listed batches once and exact uncovered intervals."""
    uri = Path(database).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as connection:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        scan = connection.execute(
            "SELECT id FROM source_scans WHERE source = ? ORDER BY id DESC LIMIT 1",
            (SOURCE,),
        ).fetchone()
        if scan is None:
            return None
        selected, missing = {}, []
        for reset, first, last in ranges:
            rows = connection.execute(
                """SELECT object_key, first_ledger, last_ledger, size_bytes
                   FROM source_objects
                   WHERE source = ? AND last_seen_scan = ? AND reset_date = ?
                   AND first_ledger <= ? AND last_ledger >= ?
                   ORDER BY first_ledger, last_ledger, object_key""",
                (SOURCE, scan[0], reset, last, first),
            )
            cursor = first
            for key, low, high, size in rows:
                if (not isinstance(key, str) or not key.startswith(
                        "v1.1/stellar/ledgers/testnet/" + reset + "/")
                        or any(type(n) is not int for n in (low, high, size))
                        or not 2 <= low <= high <= MAX_LEDGER or size <= 0):
                    raise sqlite3.DatabaseError("invalid source object metadata")
                identity = (reset, key)
                if identity not in selected:
                    if len(selected) >= MAX_OBJECTS:
                        raise OverflowError("Selection exceeds 2000 source objects; narrow the ranges.")
                    selected[identity] = {
                        **range_row(reset, low, high), "object_key": key, "size_bytes": size,
                    }
                if low > cursor:
                    missing.append(range_row(reset, cursor, min(last, low - 1)))
                cursor = max(cursor, high + 1)
            if cursor <= last:
                missing.append(range_row(reset, cursor, last))
        return {
            "scan_id": scan[0],
            "ranges": [range_row(*row) for row in ranges],
            "objects": sorted(selected.values(), key=lambda row: (
                row["reset_date"], row["first_ledger"], row["last_ledger"], row["object_key"])),
            "missing_ranges": missing,
            "scope": "Latest completed source listing only; not imported or verified.",
        }


def resolve_request(query, database):
    try:
        ranges = parse_selection(query)
    except (ValueError, TypeError, RecursionError):
        return "400 Bad Request", {"error": "Invalid ledger selection; supply 1–100 reset-qualified inclusive ranges."}
    if not database:
        return "503 Service Unavailable", {"error": "Source inventory is not configured."}
    try:
        plan = resolve_objects(database, ranges)
    except OverflowError as exc:
        return "413 Payload Too Large", {"error": str(exc)}
    except (OSError, ValueError, sqlite3.Error):
        return "503 Service Unavailable", {"error": "Source inventory is temporarily unavailable."}
    if plan is None:
        return "503 Service Unavailable", {"error": "No completed source inventory scan."}
    return "200 OK", plan
