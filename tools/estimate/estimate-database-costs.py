#!/usr/bin/env python3
"""Price a completed sampled archive storage estimate without contacting providers."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
from datetime import date
from fractions import Fraction
import json
from pathlib import Path
import re
import sys

UNITS = {"GB": 10**9, "GiB": 2**30}
DECIMAL = re.compile(r"[0-9]+(?:\.[0-9]+)?")


def amount(value, label, minimum=0, positive=False):
    if not isinstance(value, str) or len(value) > 32 or not DECIMAL.fullmatch(value):
        raise ValueError(f"{label} must be a finite nonnegative decimal")
    number = Fraction(value)
    if number < minimum or (positive and number == 0):
        raise ValueError(f"invalid {label}")
    return number


def integer(row, key, minimum=0):
    value = row.get(key)
    if type(value) is not int or value < minimum:
        raise ValueError(f"invalid or missing {key}")
    return value


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def invalid_constant(value):
    raise ValueError("non-finite JSON number: " + value)


def sampled_sizes(report):
    """Reject listing-only, incomplete, or inconsistent sampled reports."""
    if not isinstance(report, dict) or not isinstance(report.get("resets"), list):
        raise ValueError("expected a sampled storage estimate")
    for key in ("sample_method", "database_model", "sample_scope"):
        if not isinstance(report.get(key), str) or not report[key].strip():
            raise ValueError("missing sampled estimate metadata: " + key)
    keys = ("decoded_bytes", "database_bytes")
    totals = {key: integer(report, "estimated_total_" + key) for key in keys}
    counts = {"objects": integer(report, "total_objects"),
              "compressed_bytes": integer(report, "total_compressed_bytes")}
    aggregate = dict.fromkeys((*keys, *counts), 0)
    dates = set()
    for row in report["resets"]:
        if not isinstance(row, dict):
            raise ValueError("invalid reset estimate")
        reset = row.get("reset_date")
        if (not isinstance(reset, str) or date.fromisoformat(reset).isoformat() != reset
                or reset in dates):
            raise ValueError("invalid or duplicate reset")
        dates.add(reset)
        objects = integer(row, "object_count")
        compressed = integer(row, "compressed_bytes")
        samples = row.get("samples")
        if (not isinstance(samples, list) or bool(objects) != bool(samples)
                or bool(objects) != bool(compressed)):
            raise ValueError("missing or inconsistent samples")
        sums = dict.fromkeys((*keys, *counts), 0)
        seen = set()
        for sample in samples:
            if not isinstance(sample, dict):
                raise ValueError("invalid sample")
            identity = sample.get("key")
            if not isinstance(identity, str) or not identity or identity in seen:
                raise ValueError("invalid or duplicate sample key")
            seen.add(identity)
            sampled = integer(sample, "compressed_bytes", 1)
            population = integer(sample, "stratum_compressed_bytes", sampled)
            sums["objects"] += integer(sample, "stratum_objects", 1)
            sums["compressed_bytes"] += population
            for key in keys:
                measured = integer(sample, key, 1)
                projected = integer(sample, "estimated_" + key, 1)
                if projected != (population * measured + sampled - 1) // sampled:
                    raise ValueError("inconsistent stratum projection: " + key)
                sums[key] += projected
        expected = {key: integer(row, "estimated_" + key) for key in keys}
        expected.update(objects=objects, compressed_bytes=compressed)
        if sums != expected:
            raise ValueError("inconsistent reset totals")
        for key, value in sums.items():
            aggregate[key] += value
    if aggregate != {**totals, **counts}:
        raise ValueError("inconsistent selection totals")
    return aggregate


def ceiling(value, places):
    scale = 10**places
    scaled = value * scale
    whole = -(-scaled.numerator // scaled.denominator)
    return f"{whole // scale}.{whole % scale:0{places}d}"


def estimate_costs(report, *, storage_rate, processing_rate, throughput,
                   unit="GB", copies=1, storage_multiplier="1"):
    """Calculate recurring storage and one-time import processing separately."""
    if unit not in UNITS or type(copies) is not int or not 1 <= copies <= 1000:
        raise ValueError("invalid billing unit or database copy count")
    storage = amount(storage_rate, "storage rate")
    processing = amount(processing_rate, "processing rate")
    speed = amount(throughput, "decoded throughput", positive=True)
    multiplier = amount(storage_multiplier, "storage multiplier", minimum=1)
    sizes = sampled_sizes(report)
    bytes_needed = sizes["database_bytes"] * copies * multiplier
    allocated = -(-bytes_needed.numerator // bytes_needed.denominator)
    hours = Fraction(sizes["decoded_bytes"], UNITS[unit]) / speed
    monthly = Fraction(allocated, UNITS[unit]) * storage
    return {
        "schema": "stellar-testnet-database-cost-estimate-v1",
        "currency": "USD",
        "assumptions": {
            "billing_unit": unit,
            "bytes_per_unit": UNITS[unit],
            "storage_usd_per_unit_month": storage_rate,
            "processing_usd_per_hour": processing_rate,
            "decoded_units_per_hour": throughput,
            "database_copies": copies,
            "storage_multiplier": storage_multiplier,
        },
        "sampled_selection": {
            "object_count": sizes["objects"],
            "compressed_bytes": sizes["compressed_bytes"],
            "estimated_decoded_bytes": sizes["decoded_bytes"],
            "estimated_database_bytes": sizes["database_bytes"],
            "database_model": report["database_model"],
            "sample_method": report["sample_method"],
            "sample_scope": report["sample_scope"],
        },
        "estimated_billable_database_bytes": allocated,
        "estimated_processing_hours": ceiling(hours, 3),
        "estimated_monthly_storage_usd": ceiling(monthly, 2),
        "estimated_annual_storage_usd": ceiling(monthly * 12, 2),
        "estimated_one_time_processing_usd": ceiling(hours * processing, 2),
        "scope": (
            "Scenario for listed whole objects in the sampled selection only. "
            "Storage assumes constant capacity and the specified copies and multiplier. "
            "Processing assumes one end-to-end import at the supplied aggregate hourly "
            "rate and effective decoded-byte throughput. Costs are rounded upward "
            "independently to cents, hours to thousandths; no live prices or bills. "
            "Excludes object storage, separately billed I/O, requests, transfers, "
            "minimum billing increments, idle compute, taxes, and missing history. "
            "Allow for additional indexes, WAL, staging, backups, and growth separately."
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="JSON output from estimate-storage.py --sample")
    parser.add_argument("--storage-usd-per-unit-month", required=True)
    parser.add_argument("--processing-usd-per-hour", required=True)
    parser.add_argument("--decoded-units-per-hour", required=True)
    parser.add_argument("--unit", choices=UNITS, default="GB")
    parser.add_argument("--copies", type=int, default=1)
    parser.add_argument("--storage-multiplier", default="1")
    args = parser.parse_args()
    try:
        with args.report.open(encoding="utf-8") as stream:
            report = json.load(stream, object_pairs_hook=unique_fields,
                               parse_constant=invalid_constant)
        result = estimate_costs(
            report, storage_rate=args.storage_usd_per_unit_month,
            processing_rate=args.processing_usd_per_hour,
            throughput=args.decoded_units_per_hour, unit=args.unit,
            copies=args.copies, storage_multiplier=args.storage_multiplier,
        )
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        parser.exit(1, f"error: {exc}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    sys.exit(main())
