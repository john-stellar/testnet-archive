#!/usr/bin/env python3
"""Report collection failures and reset-specific coverage gaps."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import http.client
import json
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

from tools.admin.notifications import notify_admin, resolve_recipient
from testnet_archive import audit, coverage, inventory


def missing(first, last, ranges):
    """Subtract merged inclusive intervals without enumerating ledgers."""
    cursor = first
    for low, high in coverage(ranges)["ranges"]:
        if high < cursor:
            continue
        if low > last:
            break
        if low > cursor:
            yield [cursor, low - 1]
        cursor = max(cursor, high + 1)
    if cursor <= last:
        yield [cursor, last]


def assess(*, archive=None, reset=None, collection_exit_code=0,
           inventory_loader=inventory, audit_loader=audit):
    alerts = []
    if collection_exit_code:
        alerts.append({"kind": "collection-failed", "exit_code": collection_exit_code})

    # Check each source independently so an outage cannot hide local failures.
    local = None
    if archive is not None:
        try:
            local = audit_loader(archive)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            alerts.append({"kind": "audit-failed", "error_type": type(exc).__name__})
        if local is not None and local["failed"]:
            alerts.append({"kind": "backup-verification-failed", "count": local["failed"]})

    try:
        remote = inventory_loader(reset)["resets"]
    except (OSError, ValueError, TypeError, ET.ParseError, http.client.HTTPException) as exc:
        alerts.append({"kind": "inventory-failed", "error_type": type(exc).__name__})
        remote = None

    if remote is not None and not remote:
        alerts.append({"kind": "no-source-resets"})
    for date, report in sorted((remote or {}).items()):
        ranges = report["ranges"]
        if not ranges:
            alerts.append({"kind": "empty-source-reset", "reset_date": date})
            continue
        gaps = list(missing(2, ranges[-1][1], ranges))
        if gaps:
            alerts.append({"kind": "source-coverage-gap", "reset_date": date, "ranges": gaps})
        if local is not None:
            saved = local["resets"].get(date, {}).get("ranges", [])
            # Only assess currently published intervals here: unavailable source
            # history is a separate alert, not a downloadable backlog.
            backlog = [gap for first, last in ranges for gap in missing(first, last, saved)]
            if backlog:
                alerts.append({"kind": "collection-coverage-gap", "reset_date": date,
                               "ranges": backlog})

    if local is not None:
        for date, report in sorted(local["resets"].items()):
            if reset is not None and date != reset:
                continue
            ranges = report["ranges"]
            if ranges:
                gaps = list(missing(2, ranges[-1][1], ranges))
                if gaps:
                    alerts.append({"kind": "local-coverage-gap", "reset_date": date, "ranges": gaps})

    return {
        "scope": "Observed source and byte-audited local ranges; terminal ledgers and "
                 "consensus authenticity are unknown. Local checks require --archive.",
        "alerts": alerts,
        "failed": len(alerts),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Persistent local archive root")
    parser.add_argument("--reset", help="Limit source and local coverage to one reset")
    parser.add_argument("--collection-exit-code", type=int, default=0,
                        help="Exit status of the preceding collection job")
    parser.add_argument("--recipient", help="Administrator mailbox; overrides ARCHIVE_ADMIN_NOTIFICATION_EMAIL")
    parser.add_argument("--notification-state", type=Path,
                        help="Private persistent deduplication state (defaults to the user state directory)")
    args = parser.parse_args(argv)
    try:
        recipient = resolve_recipient(args.recipient)
        report = assess(archive=args.archive, reset=args.reset,
                        collection_exit_code=args.collection_exit_code)
        print(json.dumps(report, indent=2))
        for alert in report["alerts"]:
            print("ALERT: " + json.dumps(alert, sort_keys=True), file=sys.stderr)
        notify_admin("collection", report["alerts"], recipient=recipient,
                     state_path=args.notification_state)
        return 1 if report["failed"] else 0
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        print("ALERT: collection monitoring or administrator notification failed: "
              + type(exc).__name__, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
