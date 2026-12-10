#!/usr/bin/env python3
"""Persist complete public Galexie inventory observations in a local database."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[1]))
import tools as _tools  # Configure grouped tool imports.

import argparse
from contextlib import closing
from datetime import datetime, timezone
import http.client
import json
from pathlib import Path
import sqlite3
import xml.etree.ElementTree as ET

import testnet_archive as archive

SOURCE = archive.BUCKET + "/" + archive.PREFIX
SCHEMA = (
    """CREATE TABLE IF NOT EXISTS source_scans (
        id INTEGER PRIMARY KEY,
        source TEXT NOT NULL,
        observed_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS source_objects (
        source TEXT NOT NULL,
        reset_date TEXT NOT NULL,
        object_key TEXT NOT NULL,
        relative_key TEXT NOT NULL,
        first_ledger INTEGER NOT NULL CHECK (first_ledger >= 2),
        last_ledger INTEGER NOT NULL CHECK (last_ledger BETWEEN first_ledger AND 4294967295),
        size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
        compression TEXT NOT NULL CHECK (compression = 'zstd'),
        first_seen_scan INTEGER NOT NULL REFERENCES source_scans(id),
        last_seen_scan INTEGER NOT NULL REFERENCES source_scans(id),
        PRIMARY KEY (source, reset_date, object_key),
        CHECK (last_seen_scan >= first_seen_scan)
    )""",
    """CREATE INDEX IF NOT EXISTS source_objects_ledger_range
        ON source_objects(source, reset_date, first_ledger, last_ledger)""",
    """CREATE INDEX IF NOT EXISTS source_scans_source
        ON source_scans(source, id)""",
    """CREATE VIEW IF NOT EXISTS source_object_status AS
        SELECT objects.*, first_scan.observed_at AS first_seen_at,
               last_scan.observed_at AS last_seen_at,
               CASE WHEN objects.last_seen_scan = (
                   SELECT MAX(id) FROM source_scans WHERE source = objects.source
               ) THEN 1 ELSE 0 END AS listed_in_latest_scan
        FROM source_objects AS objects
        JOIN source_scans AS first_scan ON first_scan.id = objects.first_seen_scan
        JOIN source_scans AS last_scan ON last_scan.id = objects.last_seen_scan""",
)


def rows(report):
    """Revalidate discovery metadata; no bytes or authenticity are inferred."""
    if report.get("source") != SOURCE or not isinstance(report.get("resets"), dict):
        raise ValueError("unexpected discovery inventory source or structure")
    seen = set()
    for reset, summary in report["resets"].items():
        archive.backref.validate_reset_date(reset)
        for entry in summary["batches"]:
            relative = entry["key"]
            key, first, last = archive.object_key(reset, relative)
            size = entry["size_bytes"]
            if (type(size) is not int or not 0 < size <= 2**63 - 1
                    or type(entry["first"]) is not int or type(entry["last"]) is not int
                    or (first, last) != (entry["first"], entry["last"])):
                raise ValueError("invalid discovered object metadata")
            identity = (reset, key)
            if identity in seen:
                raise ValueError("duplicate discovered object")
            seen.add(identity)
            yield (SOURCE, reset, key, relative, first, last, size, "zstd")


def refresh(database, **options):
    """Serialize complete scans and atomically upsert observations.

    A listing failure or database error leaves the previous successful scan
    intact. Missing objects are retained, not deleted or marked as imported.
    """
    if "reset" in options:
        raise ValueError("source catalog requires a complete all-reset inventory")
    with closing(sqlite3.connect(database, timeout=60)) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        with connection:
            # Acquire the writer reservation before listing, so an older
            # concurrent scan cannot overwrite a more recent observation.
            connection.execute("BEGIN IMMEDIATE")
            for statement in SCHEMA:
                connection.execute(statement)
            report = archive.inventory(**options)
            # Never accept a reset-filtered scan as a complete global scan.
            cursor = connection.execute(
                "INSERT INTO source_scans(source, observed_at) VALUES (?, ?)",
                (SOURCE, datetime.now(timezone.utc).isoformat()),
            )
            scan = cursor.lastrowid
            count = 0
            for row in rows(report):
                connection.execute(
                    """INSERT INTO source_objects VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(source, reset_date, object_key) DO UPDATE SET
                        size_bytes = excluded.size_bytes,
                        last_seen_scan = excluded.last_seen_scan""",
                    (*row, scan, scan),
                )
                count += 1
            retained = connection.execute(
                "SELECT COUNT(*) FROM source_objects WHERE source = ?", (SOURCE,)
            ).fetchone()[0]
        return {"scan_id": scan, "listed_objects": count,
                "previously_seen_not_listed": retained - count,
                "scope": "Public listing observations only; not imported or verified."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Persistent SQLite file on the collection host")
    parser.add_argument("--limit", type=int, default=1000, help="S3 page size")
    parser.add_argument("--attempts", type=int, default=3)
    args = parser.parse_args()
    try:
        print(json.dumps(refresh(args.database, limit=args.limit, attempts=args.attempts), indent=2))
    except (OSError, ValueError, sqlite3.Error, ET.ParseError, http.client.HTTPException) as exc:
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    main()
