"""Resolve inclusive reset-qualified ledger selections against a completed scan."""

from contextlib import closing
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext
import json
import re
from pathlib import Path
import sqlite3
from urllib.parse import parse_qs

if __package__:
    from .import_time_range import read_metadata
else:
    from import_time_range import read_metadata

RESOLVE_ROUTE = "/admin/imports/resolve"
SOURCE = "https://aws-public-blockchain.s3.amazonaws.com/v1.1/stellar/ledgers/testnet/"
MAX_LEDGER = 2**32 - 1
MAX_RANGES = 100
MAX_OBJECTS = 2000
MAX_QUERY = 32768
MAX_COMPRESSED_BYTES = 100 * 2**30
MAX_LEDGER_RECORDS = 2_000_000
OBJECT_LIMIT_ENV = "TESTNET_ARCHIVE_MAX_IMPORT_OBJECTS"
BYTE_LIMIT_ENV = "TESTNET_ARCHIVE_MAX_IMPORT_COMPRESSED_BYTES"
RECORD_LIMIT_ENV = "TESTNET_ARCHIVE_MAX_IMPORT_LEDGER_RECORDS"


def configured_limit(settings, name, default, ceiling):
    value = settings.get(name)
    if value is None:
        return default
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,19}", value):
        raise ValueError(f"{name} must be a positive decimal integer")
    number = int(value)
    if not 1 <= number <= ceiling:
        raise ValueError(f"{name} must be between 1 and {ceiling}")
    return number


@dataclass(frozen=True)
class ImportLimits:
    max_objects: int
    max_compressed_bytes: int
    max_ledger_records: int

    @classmethod
    def from_settings(cls, settings):
        # Retain the resolver's existing hard response-size ceiling.
        return cls(
            configured_limit(settings, OBJECT_LIMIT_ENV, MAX_OBJECTS, MAX_OBJECTS),
            configured_limit(settings, BYTE_LIMIT_ENV, MAX_COMPRESSED_BYTES, 2**63 - 1),
            configured_limit(settings, RECORD_LIMIT_ENV, MAX_LEDGER_RECORDS, 2**63 - 1),
        )

    def check(self, objects, compressed_bytes, ledger_records):
        for value, limit, label in (
            (objects, self.max_objects, "source objects"),
            (compressed_bytes, self.max_compressed_bytes, "compressed bytes"),
            (ledger_records, self.max_ledger_records, "whole-batch ledger records"),
        ):
            if value > limit:
                raise OverflowError(f"Selection exceeds {limit:,} {label}; narrow the ranges.")

    def summary(self, objects, compressed_bytes, ledger_records):
        return {
            "max_objects": self.max_objects,
            "max_compressed_bytes": self.max_compressed_bytes,
            "max_ledger_records": self.max_ledger_records,
            "object_count": objects,
            "compressed_bytes": compressed_bytes,
            "ledger_records": ledger_records,
            "scope": "Gross listed whole-batch workload, including retained objects and "
                     "overlapping records from distinct objects; not decoded size or actual usage.",
        }



# Illustrative storage-only USD rates from research/durable-object-storage.md.
# Keep the date and billing units explicit; these are not live provider quotes.
STORAGE_RATE_DATE = "2026-12-05"
STORAGE_RATES = (
    ("Backblaze B2", 10**12, "6.95"),
    ("Cloudflare R2 Standard", 10**9, "0.015"),
    ("Cloudflare R2 Infrequent Access", 10**9, "0.010"),
    ("AWS S3 Glacier Deep Archive", 2**30, "0.00099"),
    ("Google Cloud Storage Archive (Iowa)", 2**30, "0.0012"),
)


def recurring_storage_cost(objects):
    """Price one full copy of the resolved compressed objects for constant capacity."""
    size = sum(row["size_bytes"] for row in objects)
    scenarios = []
    with localcontext() as context:
        context.prec = 50
        for provider, unit_bytes, rate in STORAGE_RATES:
            monthly = Decimal(size) * Decimal(rate) / Decimal(unit_bytes)
            scenarios.append({
                "provider": provider,
                "billing_unit_bytes": unit_bytes,
                "usd_per_unit_month": rate,
                "monthly_usd": format(monthly, ".6f"),
                "annual_usd": format(monthly * 12, ".6f"),
            })
    return {
        "compressed_bytes": size,
        "object_count": len(objects),
        "currency": "USD",
        "rates_as_of": STORAGE_RATE_DATE,
        "scenarios": scenarios,
        "scope": "One full copy of listed compressed objects, constant capacity, "
                 "storage only; illustrative gross rates, not a bill or live quote. "
                 "Excludes missing history, manifests, free allowances, requests, "
                 "retrieval, transfer, replication, minimum-duration and metadata "
                 "charges, taxes, growth, and provider billing rounding. "
                 "Amounts rounded to six decimal places; annual uses unrounded monthly cost.",
    }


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


def resolve_objects(database, ranges, retained=None, *, limits=None):
    """Return a bounded plan of whole intersecting batches and uncovered intervals."""
    limits = ImportLimits.from_settings({}) if limits is None else limits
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
        compressed_bytes = ledger_records = 0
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
                    compressed_bytes += size
                    ledger_records += high - low + 1
                    limits.check(len(selected) + 1, compressed_bytes, ledger_records)
                    selected[identity] = {
                        **range_row(reset, low, high), "object_key": key, "size_bytes": size,
                    }
                if low > cursor:
                    missing.append(range_row(reset, cursor, min(last, low - 1)))
                cursor = max(cursor, high + 1)
            if cursor <= last:
                missing.append(range_row(reset, cursor, last))
        objects = list(selected.values())
        new = [row for row in objects if retained is None or (
            row["reset_date"], row["object_key"], row["first_ledger"],
            row["last_ledger"], row["size_bytes"]) not in retained]
        gross_bytes = sum(row["size_bytes"] for row in objects)
        new_bytes = sum(row["size_bytes"] for row in new)
        return {
            "recurring_storage_cost": recurring_storage_cost(objects),
            "import_size_limits": limits.summary(len(selected), compressed_bytes, ledger_records),
            "incremental_storage": {
                "retention_status": "unknown" if retained is None else "snapshot",
                "retained_object_count": len(objects) - len(new),
                "retained_compressed_bytes": gross_bytes - new_bytes,
                "incremental_object_count": len(new),
                "incremental_compressed_bytes": new_bytes,
                "scope": "Exact destination snapshot matches only; unmatched objects count in full. "
                         "Not a live destination or upstream digest check.",
            },
            "incremental_recurring_storage_cost": recurring_storage_cost(new),
            "scan_id": scan[0],
            "ranges": [range_row(*row) for row in ranges],
            "objects": sorted(selected.values(), key=lambda row: (
                row["reset_date"], row["first_ledger"], row["last_ledger"], row["object_key"])),
            "missing_ranges": missing,
            "scope": "Latest completed source listing only; not imported or verified.",
        }


def resolve_request(query, database, retained_catalog=None, *, limits=None):
    try:
        ranges = parse_selection(query)
    except (ValueError, TypeError, RecursionError):
        return "400 Bad Request", {"error": "Invalid ledger selection; supply 1–100 reset-qualified inclusive ranges."}
    if not database:
        return "503 Service Unavailable", {"error": "Source inventory is not configured."}
    try:
        retained = read_metadata(retained_catalog) if retained_catalog else None
        plan = resolve_objects(database, ranges, retained, limits=limits)
    except OverflowError as exc:
        return "413 Payload Too Large", {"error": str(exc)}
    except (OSError, ValueError, TypeError, RecursionError, sqlite3.Error):
        return "503 Service Unavailable", {"error": "Source inventory or retention snapshot is temporarily unavailable."}
    if plan is None:
        return "503 Service Unavailable", {"error": "No completed source inventory scan."}
    return "200 OK", plan
