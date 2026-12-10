#!/usr/bin/env python3
"""Persist complete public Testnet reset observations in a SQLite catalog."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import http.client
import json
import sqlite3
import sys
import xml.etree.ElementTree as ET
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import testnet_archive as archive
import testnet_backref as backref

SOURCE = archive.BUCKET + "/" + archive.PREFIX
SCHEMA = """
CREATE TABLE IF NOT EXISTS discovered_resets (
    source TEXT NOT NULL,
    reset_date TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    last_checked_at TEXT NOT NULL,
    upstream_visible INTEGER NOT NULL CHECK (upstream_visible IN (0, 1)),
    batch_count INTEGER NOT NULL CHECK (batch_count >= 0),
    size_bytes INTEGER NOT NULL CHECK (size_bytes >= 0),
    first_available_ledger INTEGER,
    last_available_ledger INTEGER,
    PRIMARY KEY (source, reset_date),
    CHECK ((batch_count = 0 AND first_available_ledger IS NULL
            AND last_available_ledger IS NULL) OR
           (batch_count > 0 AND first_available_ledger IS NOT NULL
            AND last_available_ledger IS NOT NULL
            AND first_available_ledger >= 2
            AND last_available_ledger >= first_available_ledger))
)
"""


def records(connection):
    """Return deterministic, reset-qualified observations, not imported history."""
    connection.row_factory = sqlite3.Row
    rows = connection.execute(
        "SELECT * FROM discovered_resets WHERE source = ? ORDER BY reset_date",
        (SOURCE,),
    )
    return [dict(row, upstream_visible=bool(row["upstream_visible"])) for row in rows]


def refresh(database, **options):
    """Commit one complete inventory or roll back, including missing-prefix flags."""
    with closing(sqlite3.connect(database, timeout=30)) as connection, connection:
        # Serialize refreshes so a slower, older scan cannot overwrite a newer one.
        # Readers can still inspect the previously committed catalog during discovery.
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(SCHEMA)
        inventory = archive.inventory(**options)
        if inventory["source"] != SOURCE:
            raise ValueError("unexpected reset inventory source")
        observed_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        connection.execute(
            "UPDATE discovered_resets SET upstream_visible = 0, last_checked_at = ? "
            "WHERE source = ?", (observed_at, SOURCE),
        )
        for reset, row in inventory["resets"].items():
            backref.validate_reset_date(reset)
            connection.execute("""
                INSERT INTO discovered_resets (
                    source, reset_date, first_seen_at, last_seen_at, last_checked_at,
                    upstream_visible, batch_count, size_bytes,
                    first_available_ledger, last_available_ledger
                ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
                ON CONFLICT(source, reset_date) DO UPDATE SET
                    last_seen_at = excluded.last_seen_at,
                    last_checked_at = excluded.last_checked_at,
                    upstream_visible = 1,
                    batch_count = excluded.batch_count,
                    size_bytes = excluded.size_bytes,
                    first_available_ledger = excluded.first_available_ledger,
                    last_available_ledger = excluded.last_available_ledger
            """, (SOURCE, reset, observed_at, observed_at, observed_at,
                  row["batch_count"], row["size_bytes"],
                  row["first_available_ledger"], row["last_available_ledger"]))
        return records(connection)


def read(database):
    """Reopen an existing catalog without requiring network or write access."""
    uri = Path(database).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        return records(connection)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=1000, help="S3 page size")
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--list", action="store_true", help="Read saved observations only")
    args = parser.parse_args()
    try:
        rows = (read(args.database) if args.list else
                refresh(args.database, limit=args.limit, attempts=args.attempts))
        print(json.dumps({
            "scope": "Upstream listing observations only; not imported or verified history.",
            "resets": rows,
        }, indent=2))
        return 0
    except (OSError, ValueError, TypeError, sqlite3.Error, ET.ParseError,
            http.client.HTTPException) as exc:
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
