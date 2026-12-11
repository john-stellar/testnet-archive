#!/usr/bin/env python3
"""Report retained object capacity, growth forecasts, and billing alerts."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from tools.admin.notifications import notify_admin, resolve_recipient

from object_storage import LocalObjectStorage
from storage_growth import observe_growth
from storage_quota import StoragePolicy, assess


ENV = "TESTNET_ARCHIVE_STORAGE_ALERTS_"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--local-root", default=os.environ.get(ENV + "LOCAL_ROOT"))
    target.add_argument("--bucket", default=os.environ.get(ENV + "BUCKET"))
    parser.add_argument("--endpoint-url", default=os.environ.get(ENV + "ENDPOINT_URL"))
    parser.add_argument("--region", default=os.environ.get(ENV + "REGION", "us-east-1"))
    parser.add_argument("--prefix", default=os.environ.get(ENV + "PREFIX", ""))
    parser.add_argument("--max-bytes", type=int, default=os.environ.get(ENV + "MAX_BYTES"))
    parser.add_argument("--monthly-budget-usd", default=os.environ.get(ENV + "MONTHLY_BUDGET_USD"))
    parser.add_argument("--monthly-usd-per-gb", default=os.environ.get(ENV + "MONTHLY_USD_PER_GB"))
    parser.add_argument("--warning-percent", type=int,
                        default=os.environ.get(ENV + "WARNING_PERCENT", "80"))
    parser.add_argument("--month-to-date-usd",
                        default=os.environ.get(ENV + "MONTH_TO_DATE_USD") or None)
    parser.add_argument("--state", type=Path, default=os.environ.get(ENV + "STATE"))
    parser.add_argument("--growth-window-hours", type=int,
                        default=os.environ.get(ENV + "GROWTH_WINDOW_HOURS", "24"))
    parser.add_argument("--growth-warning-days", type=int,
                        default=os.environ.get(ENV + "GROWTH_WARNING_DAYS", "30"))
    parser.add_argument("--growth-critical-days", type=int,
                        default=os.environ.get(ENV + "GROWTH_CRITICAL_DAYS", "7"))
    parser.add_argument("--recipient", help="Administrator mailbox; overrides ARCHIVE_ADMIN_NOTIFICATION_EMAIL")
    parser.add_argument("--notification-state", type=Path,
                        help="Private persistent deduplication state (defaults to the user state directory)")
    args = parser.parse_args(argv)
    try:
        recipient = resolve_recipient(args.recipient)
    except ValueError as exc:
        parser.error(str(exc))
    if bool(args.local_root) == bool(args.bucket):
        parser.error("select exactly one of --local-root or --bucket")
    if args.max_bytes is None or args.monthly_budget_usd is None or args.monthly_usd_per_gb is None:
        parser.error("--max-bytes, --monthly-budget-usd, and --monthly-usd-per-gb are required")
    if args.local_root and (args.endpoint_url or args.prefix):
        parser.error("--endpoint-url and --prefix require --bucket")
    if not 1 <= args.growth_window_hours <= 90 * 24:
        parser.error("Growth window must be between 1 and 2160 hours")
    if not 1 <= args.growth_critical_days <= args.growth_warning_days <= 3650:
        parser.error("Growth thresholds must be 1-3650 days, with critical <= warning")
    try:
        policy = StoragePolicy(args.max_bytes, args.monthly_budget_usd,
                               args.monthly_usd_per_gb, args.warning_percent)
        if args.local_root:
            storage = LocalObjectStorage(args.local_root)
            if args.state is not None:
                state_path = args.state.resolve()
                if state_path == storage.root or storage.root in state_path.parents:
                    raise ValueError("Growth state must be outside the local storage root")
        else:
            from s3_object_storage import S3ObjectStorage
            storage = S3ObjectStorage.connect(args.bucket, endpoint_url=args.endpoint_url or None,
                                              region_name=args.region, prefix=args.prefix)
        report = assess(storage, policy, month_to_date_usd=args.month_to_date_usd)
        if args.state is not None:
            growth = observe_growth(
                args.state, report["retained_bytes"], policy.max_bytes,
                window_hours=args.growth_window_hours,
                warning_days=args.growth_warning_days,
                critical_days=args.growth_critical_days,
            )
            report["growth"] = growth
            report["alerts"].extend(growth["alerts"])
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
