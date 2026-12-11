#!/usr/bin/env python3
"""Report retained object capacity and estimated or reported billing alerts."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import json
from pathlib import Path
import subprocess
import sys

from tools.admin.notifications import notify_admin, resolve_recipient
from object_storage import LocalObjectStorage
from storage_quota import StoragePolicy, assess


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--local-root")
    target.add_argument("--bucket")
    parser.add_argument("--endpoint-url")
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--prefix", default="")
    parser.add_argument("--max-bytes", type=int, required=True)
    parser.add_argument("--monthly-budget-usd", required=True)
    parser.add_argument("--monthly-usd-per-gb", required=True)
    parser.add_argument("--warning-percent", type=int, default=80)
    parser.add_argument("--month-to-date-usd", help="Optional current provider-reported USD spend")
    parser.add_argument("--recipient", help="Administrator mailbox; overrides ARCHIVE_ADMIN_NOTIFICATION_EMAIL")
    parser.add_argument("--notification-state", type=Path,
                        help="Private persistent deduplication state (defaults to the user state directory)")
    args = parser.parse_args(argv)
    try:
        recipient = resolve_recipient(args.recipient)
    except ValueError as exc:
        parser.error(str(exc))
    if args.local_root and (args.endpoint_url or args.prefix):
        parser.error("--endpoint-url and --prefix require --bucket")
    try:
        policy = StoragePolicy(args.max_bytes, args.monthly_budget_usd,
                               args.monthly_usd_per_gb, args.warning_percent)
        if args.local_root:
            storage = LocalObjectStorage(args.local_root)
        else:
            from s3_object_storage import S3ObjectStorage
            storage = S3ObjectStorage.connect(args.bucket, endpoint_url=args.endpoint_url,
                                              region_name=args.region, prefix=args.prefix)
        report = assess(storage, policy, month_to_date_usd=args.month_to_date_usd)
    except Exception as exc:
        # Do not log SDK exception payloads, endpoint details, or credentials.
        print("ALERT: storage assessment failed: " + type(exc).__name__, file=sys.stderr)
        try:
            notify_admin("storage", [{"kind": "storage-assessment-failed",
                                      "error_type": type(exc).__name__}],
                         recipient=recipient, state_path=args.notification_state)
        except (OSError, ValueError, TypeError, subprocess.SubprocessError) as notify_error:
            print("ALERT: administrator notification failed: "
                  + type(notify_error).__name__, file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    for alert in report["alerts"]:
        print("ALERT: " + json.dumps(alert, sort_keys=True), file=sys.stderr)
    try:
        notify_admin("storage", report["alerts"], recipient=recipient,
                     state_path=args.notification_state)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        print("ALERT: administrator notification failed: " + type(exc).__name__, file=sys.stderr)
        return 2
    return 1 if report["alerts"] else 0


if __name__ == "__main__":
    sys.exit(main())
