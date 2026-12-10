#!/usr/bin/env python3
"""Estimate Testnet archive storage from listings and optional verified samples."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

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


from datalake_discovery import (
    iter_entries, estimate, validate_selection, selected_missing_ranges as missing_ranges,
    sample_strata, scaled_bytes, sample_estimate,
)


def entries(page_reader, reset=None, *, attempts=3):
    return iter_entries(reset, page_loader=page_reader, attempts=attempts)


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
