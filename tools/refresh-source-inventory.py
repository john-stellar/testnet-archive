#!/usr/bin/env python3
"""Refresh a durable, timestamped snapshot of all public Testnet source objects."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[1]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import fcntl
import http.client
import json
import os
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import testnet_archive as archive


def refresh(destination, **options):
    """Serialize scans; publish only after every listing page succeeds."""
    if "reset" in options:
        raise ValueError("scheduled refresh must include every reset")
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    lock_path = destination.with_name(destination.name + ".lock")
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        started = datetime.now(timezone.utc).isoformat()
        report = archive.inventory(**options)
        if report["source"] != archive.BUCKET + "/" + archive.PREFIX:
            raise ValueError("unexpected inventory source")
        snapshot = dict(report, scan_started_at=started,
                        observed_at=datetime.now(timezone.utc).isoformat())
        # A temporary file on the same filesystem keeps readers from seeing
        # partial JSON. Failed scans/writes never replace the existing snapshot.
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=destination.parent,
                prefix="." + destination.name + ".", suffix=".tmp", delete=False,
            ) as output:
                temporary = Path(output.name)
                json.dump(snapshot, output, indent=2, allow_nan=False)
                output.write("\n")
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, destination)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return {"observed_at": snapshot["observed_at"],
                "reset_count": len(snapshot["resets"]),
                "batch_count": sum(row["batch_count"] for row in snapshot["resets"].values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=1000, help="S3 page size, not total limit")
    parser.add_argument("--attempts", type=int, default=3)
    args = parser.parse_args()
    if not 1 <= args.limit <= 1000 or args.attempts < 1:
        parser.error("invalid page size or retry count")
    try:
        print(json.dumps(refresh(args.output, limit=args.limit, attempts=args.attempts)))
    except (OSError, ValueError, TypeError, ET.ParseError, http.client.HTTPException) as exc:
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    main()
