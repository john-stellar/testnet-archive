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
import testnet_backref as backref
from datalake_discovery import SOURCE, discover as discover_batches


def read_previous_snapshot(path):
    """Load a complete prior inventory or discovery report as a validated baseline."""
    if path is None:
        return None
    with Path(path).open(encoding="utf-8") as stream:
        report = json.load(stream, object_pairs_hook=backref.unique_keys)
    if not isinstance(report, dict):
        raise ValueError("previous inventory must be a JSON object")

    discovery = report.get("discovery")
    if isinstance(discovery, dict) and isinstance(discovery.get("snapshot"), dict):
        return discovery["snapshot"]
    if isinstance(report.get("snapshot"), dict):
        return report["snapshot"]
    if report.get("source") == SOURCE and isinstance(report.get("resets"), dict):
        resets = {}
        for reset, row in report["resets"].items():
            if not isinstance(row, dict) or not isinstance(row.get("batches"), list):
                raise ValueError("previous inventory contains an invalid reset")
            resets[reset] = row["batches"]
        return {"schema_version": 1, "source": SOURCE, "resets": resets}
    raise ValueError("previous inventory lacks a discovery snapshot")


def refresh(destination, *, previous=None, **options):
    """Serialize complete scans and publish both the inventory and its change report."""
    if "reset" in options:
        raise ValueError("scheduled refresh must include every reset")
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    lock_path = destination.with_name(destination.name + ".lock")
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        baseline_path = previous if previous is not None else (
            destination if destination.is_file() else None)
        baseline = read_previous_snapshot(baseline_path)
        started = datetime.now(timezone.utc).isoformat()
        report = archive.inventory(**options)
        if report["source"] != SOURCE:
            raise ValueError("unexpected inventory source")
        observed = datetime.now(timezone.utc)
        changes = discover_batches(
            baseline,
            inventory_loader=lambda **_options: report,
            clock=lambda: observed,
        )
        snapshot = dict(report, scan_started_at=started,
                        observed_at=observed.isoformat(), discovery=changes)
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
        coverage = changes["coverage_changes"]
        return {
            "observed_at": snapshot["observed_at"],
            "reset_count": len(snapshot["resets"]),
            "batch_count": sum(row["batch_count"] for row in snapshot["resets"].values()),
            "initial_scan": changes["initial_scan"],
            "new_batch_count": len(changes["new_batches"]),
            "missing_batch_count": len(changes["missing_batches"]),
            "changed_batch_count": len(changes["changed_batches"]),
            "added_ledger_count": coverage["added_ledger_count"],
            "removed_ledger_count": coverage["removed_ledger_count"],
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--previous", type=Path, help="Previous successful inventory or discovery report")
    parser.add_argument("--limit", type=int, default=1000, help="S3 page size, not total limit")
    parser.add_argument("--attempts", type=int, default=3)
    args = parser.parse_args()
    if not 1 <= args.limit <= 1000 or args.attempts < 1:
        parser.error("invalid page size or retry count")
    try:
        print(json.dumps(refresh(args.output, previous=args.previous, limit=args.limit, attempts=args.attempts)))
    except (OSError, ValueError, TypeError, ET.ParseError, http.client.HTTPException) as exc:
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    main()
