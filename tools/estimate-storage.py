#!/usr/bin/env python3
"""Estimate Testnet archive storage from listings and optional verified samples."""

import argparse
from contextlib import closing
from datetime import date, datetime, timezone
import http.client
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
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


def sample_strata(batches, count):
    """Partition by ledger order, then choose the median compressed size in each."""
    ordered = sorted(batches, key=lambda row: (row["first"], row["last"], row["key"]))
    count = min(count, len(ordered))
    for index in range(count):
        group = ordered[index * len(ordered) // count:(index + 1) * len(ordered) // count]
        by_size = sorted(group, key=lambda row: (row["size_bytes"], row["key"]))
        yield group, by_size[len(by_size) // 2]


def scaled_bytes(total, measured, sampled):
    # Integer ceiling preserves precision even for very large archives.
    return (total * measured + sampled - 1) // sampled


def sample_estimate(reset, batches, sample_reader, count, attempts):
    samples = []
    for group, batch in sample_strata(batches, count):
        observed = sample_reader(reset, batch, attempts=attempts)
        compressed = batch["size_bytes"]
        if observed["compressed_bytes"] != compressed:
            raise ValueError("sample compressed size differs from listing")
        for field in ("decoded_bytes", "database_bytes"):
            if type(observed[field]) is not int or observed[field] <= 0:
                raise ValueError("invalid measured sample size: " + field)
        for field in ("transaction_count", "event_count"):
            if type(observed.get(field)) is not int or observed[field] < 0:
                raise ValueError("invalid measured sample count: " + field)
        population = sum(row["size_bytes"] for row in group)
        samples.append({
            **observed, "key": batch["key"], "first": batch["first"], "last": batch["last"],
            "stratum_objects": len(group), "stratum_compressed_bytes": population,
            "estimated_decoded_bytes": scaled_bytes(population, observed["decoded_bytes"], compressed),
            "estimated_database_bytes": scaled_bytes(population, observed["database_bytes"], compressed),
            "estimated_transaction_count": scaled_bytes(population, observed["transaction_count"], compressed),
            "estimated_event_count": scaled_bytes(population, observed["event_count"], compressed),
        })
    return {
        "samples": samples,
        "estimated_decoded_bytes": sum(row["estimated_decoded_bytes"] for row in samples),
        "estimated_database_bytes": sum(row["estimated_database_bytes"] for row in samples),
        "estimated_transaction_count": sum(row["estimated_transaction_count"] for row in samples),
        "estimated_event_count": sum(row["estimated_event_count"] for row in samples),
    }


def count_events(meta):
    """Count recorded non-diagnostic events across supported metadata versions."""
    if meta.v in (0, 1, 2):
        return 0
    if meta.v == 3:
        soroban = meta.v3.soroban_meta
        return len(soroban.events) if soroban is not None else 0
    if meta.v == 4:
        return len(meta.v4.events) + sum(len(op.events) for op in meta.v4.operations)
    raise ValueError("unsupported transaction metadata version")


def measure_database(artifact, reset, first, last, max_decoded_bytes, database):
    """Measure a concrete SQLite ledger-XDR and transaction-hash lookup model."""
    from testnet_archive import verify_sequences

    with closing(sqlite3.connect(database)) as connection:
        connection.executescript("""
            CREATE TABLE ledgers (
                reset_date TEXT NOT NULL, sequence INTEGER NOT NULL, xdr BLOB NOT NULL,
                PRIMARY KEY (reset_date, sequence)
            );
            CREATE TABLE transactions (
                hash BLOB NOT NULL, reset_date TEXT NOT NULL, sequence INTEGER NOT NULL
            );
            CREATE INDEX transactions_hash ON transactions(hash);
        """)

        event_count = 0

        def insert(record):
            nonlocal event_count
            arm = {0: record.v0, 1: record.v1, 2: record.v2}[record.v]
            sequence = arm.ledger_header.header.ledger_seq.uint32
            connection.execute("INSERT INTO ledgers VALUES (?, ?, ?)",
                               (reset, sequence, record.to_xdr_bytes()))
            connection.executemany("INSERT INTO transactions VALUES (?, ?, ?)",
                                   ((tx.result.transaction_hash.hash, reset, sequence)
                                    for tx in arm.tx_processing))
            event_count += sum(count_events(tx.tx_apply_processing) for tx in arm.tx_processing)

        decoded = verify_sequences(artifact, first, last, max_decoded_bytes, on_record=insert)
        connection.commit()
        pages = connection.execute("PRAGMA page_count").fetchone()[0]
        page_size = connection.execute("PRAGMA page_size").fetchone()[0]
        return {"decoded_bytes": decoded, "database_bytes": pages * page_size,
                "ledger_count": last - first + 1,
                "event_count": event_count,
                "transaction_count": connection.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]}


def measure_sample(reset, batch, *, attempts, max_compressed_bytes, max_decoded_bytes):
    from testnet_archive import collect

    if batch["size_bytes"] > max_compressed_bytes:
        raise ValueError(f"representative sample exceeds compressed limit: {reset}/{batch['key']}")
    with tempfile.TemporaryDirectory(prefix="archive-storage-") as folder:
        root = Path(folder)
        collected = collect(reset, batch["key"], root / "archive", batch["size_bytes"],
                            attempts=attempts, max_decoded_bytes=max_decoded_bytes)
        artifact = Path(collected["artifact"])
        measured = measure_database(artifact, reset, batch["first"], batch["last"],
                                    max_decoded_bytes, root / "sample.sqlite")
        if measured["decoded_bytes"] != collected["decoded_size_bytes"]:
            raise ValueError("sample decoded size changed during verification")
        return {**measured, "compressed_bytes": artifact.stat().st_size,
                "artifact_sha256": collected["artifact_sha256"]}


def estimate(page_reader, *, attempts=3, reset=None, first=None, last=None,
             sample_reader=None, samples_per_reset=3, retained=None):
    if type(samples_per_reset) is not int or not 1 <= samples_per_reset <= 100:
        raise ValueError("samples per reset must be between 1 and 100")
    validate_selection(reset, first, last)
    started = datetime.now(timezone.utc).isoformat()
    resets = []
    dates = [row["reset_date"] for row in entries(page_reader, attempts=attempts)]
    if reset is not None and reset not in dates:
        raise ValueError("reset date was not found in the public listing")
    selected = dates if reset is None else [reset]
    for reset_date in selected:
        count = total = retained_count = retained_bytes = 0
        ranges = []
        batches = []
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
            if retained is not None and (reset_date, "v1.1/stellar/ledgers/testnet/"
                    + reset_date + "/" + batch["key"], batch.get("first"),
                    batch.get("last"), size) in retained:
                retained_count += 1
                retained_bytes += size
            if sample_reader is not None:
                batches.append(batch)
        result = {"reset_date": reset_date, "object_count": count,
                  "compressed_bytes": total}
        if retained is not None:
            result.update(retained_object_count=retained_count,
                          retained_compressed_bytes=retained_bytes,
                          incremental_object_count=count - retained_count,
                          incremental_compressed_bytes=total - retained_bytes)
        if first is not None:
            gaps = missing_ranges(first, last, ranges)
            result.update(requested_range={"first": first, "last": last},
                          missing_ranges=gaps,
                          listed_ledger_count=last - first + 1 -
                          sum(high - low + 1 for low, high in gaps))
        if sample_reader is not None:
            result.update(sample_estimate(reset_date, batches, sample_reader, samples_per_reset, attempts))
        resets.append(result)
    report = {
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
    if retained is not None:
        report.update({
            "retention_status": "snapshot",
            "retained_object_count": sum(row["retained_object_count"] for row in resets),
            "retained_compressed_bytes": sum(row["retained_compressed_bytes"] for row in resets),
            "incremental_object_count": sum(row["incremental_object_count"] for row in resets),
            "incremental_compressed_bytes": sum(row["incremental_compressed_bytes"] for row in resets),
            "incremental_scope": "Exact destination snapshot matches only; unmatched objects count in full. "
                                 "Not a live destination or upstream digest check. Sampled database and "
                                 "processing estimates remain gross; retention does not prove database import.",
        })
    if sample_reader is not None:
        report.update({
            "estimated_total_decoded_bytes": sum(row["estimated_decoded_bytes"] for row in resets),
            "estimated_total_database_bytes": sum(row["estimated_database_bytes"] for row in resets),
            "estimated_total_transaction_count": sum(row["estimated_transaction_count"] for row in resets),
            "estimated_total_event_count": sum(row["estimated_event_count"] for row in resets),
            "count_scope": "Processed transactions (including failures) and recorded non-diagnostic events in transaction metadata. Full intersecting objects; overlaps counted again. No reconstruction of absent historical events.",
            "sample_method": "Equal object-count chronological strata per reset; median compressed-size object per stratum; scale measured bytes and counts by stratum compressed bytes.",
            "database_model": "SQLite raw ledger XDR, reset-qualified ledger primary key, and indexed transaction hashes. Independent sample databases include page and schema overhead.",
            "sample_scope": "Estimates cover listed objects only, including overlaps; no missing history, additional indexes, staging, WAL, replicas, or growth. Not statistical confidence bounds.",
        })
    return report



def main():
    from testnet_archive import list_page
    from import_time_range import read_metadata

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--attempts", type=int, choices=range(1, 9), default=3)
    parser.add_argument("--reset", help="Only estimate this discovered reset (YYYY-MM-DD)")
    parser.add_argument("--first", type=int, help="First selected ledger (inclusive; requires --reset)")
    parser.add_argument("--last", type=int, help="Last selected ledger (inclusive; requires --reset)")
    parser.add_argument("--retained-catalog", type=Path,
                        help="Audited timestamp catalog for the intended retention destination")
    parser.add_argument("--sample", action="store_true", help="Measure representative decoded and SQLite storage, transactions, and events")
    parser.add_argument("--samples-per-reset", type=int, choices=range(1, 101), default=3)
    parser.add_argument("--max-compressed-bytes", type=int, default=256 * 1024**2)
    parser.add_argument("--max-decoded-bytes", type=int, default=1024**3)
    args = parser.parse_args()
    if args.max_compressed_bytes <= 0 or args.max_decoded_bytes < 12:
        parser.error("invalid sample byte limits")
    sampler = None
    if args.sample:
        def sampler(reset, batch, *, attempts):
            return measure_sample(reset, batch, attempts=attempts,
                                  max_compressed_bytes=args.max_compressed_bytes,
                                  max_decoded_bytes=args.max_decoded_bytes)
    try:
        report = estimate(list_page, attempts=args.attempts, reset=args.reset,
                          first=args.first, last=args.last, sample_reader=sampler,
                          samples_per_reset=args.samples_per_reset,
                          retained=read_metadata(args.retained_catalog) if args.retained_catalog else None)
    except (OSError, ValueError, TypeError, RecursionError, ET.ParseError, http.client.HTTPException, sqlite3.Error) as exc:
        parser.exit(1, f"error: {exc}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    sys.exit(main())
