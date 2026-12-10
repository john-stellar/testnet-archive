#!/usr/bin/env python3
"""Produce coverage from audited files or committed PostgreSQL batches."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import json
from pathlib import Path

from testnet_archive import audit, DEFAULT_DECODED_LIMIT


def build_coverage(root, max_decoded_bytes=DEFAULT_DECODED_LIMIT):
    report = audit(root, verify_ledger_sequences=True,
                   max_decoded_bytes=max_decoded_bytes)
    if report["failed"]:
        raise ValueError("archive audit failed; refusing to publish incomplete coverage")
    return {
        "schema": "stellar-testnet-archive-coverage-v1",
        "resets": [
            {"reset_date": date, "ranges": summary["ranges"]}
            for date, summary in report["resets"].items()
        ],
    }


def build_committed_coverage(connection):
    """Read only completed ingestion batches from one committed SQL snapshot."""
    from ledger_ingestion import require_idle
    from import_selection_coverage import append_range

    # Do not let a caller publish its own uncommitted batch, or reuse an old
    # transaction snapshot. One statement sees a consistent committed state.
    require_idle(connection)
    resets = {}
    with connection.transaction():
        connection.execute("SET TRANSACTION READ ONLY")
        for reset, first, last in connection.execute(
            """SELECT reset_date, first_ledger, last_ledger
               FROM ingested_batches ORDER BY reset_date, first_ledger, last_ledger"""
        ):
            append_range(resets.setdefault(reset.isoformat(), []), first, last)
    return {
        "schema": "stellar-testnet-archive-coverage-v1",
        "resets": [{"reset_date": reset, "ranges": [list(pair) for pair in ranges]}
                   for reset, ranges in resets.items()],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, nargs="?")
    parser.add_argument("--committed-database", action="store_true",
                        help="Publish only committed PostgreSQL ingestion batches")
    parser.add_argument("--max-decoded-bytes", type=int, default=DEFAULT_DECODED_LIMIT)
    args = parser.parse_args()
    if args.committed_database == (args.archive is not None):
        parser.error("Supply either an archive directory or --committed-database")
    if args.committed_database:
        from database_pool import connect_utc
        import psycopg
        try:
            with connect_utc() as connection:
                snapshot = build_committed_coverage(connection)
        except (OSError, ValueError, psycopg.Error):
            parser.exit(1, "error: committed coverage query failed\n")
        print(json.dumps(snapshot, indent=2))
        return
    try:
        snapshot = build_coverage(args.archive, args.max_decoded_bytes)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"error: {exc}\n")
    print(json.dumps(snapshot, indent=2))


if __name__ == "__main__":
    main()
