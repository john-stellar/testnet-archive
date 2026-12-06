#!/usr/bin/env python3
"""Resume bulk downloads of reset-specific Galexie exports at batch boundaries."""

import argparse
import http.client
import json
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from import_history import record_bulk_job
import testnet_archive as archive
from import_progress import Progress


@record_bulk_job
def collect_bulk(root, reset=None, *, max_bytes=1024**3,
                 max_decoded_bytes=archive.DEFAULT_DECODED_LIMIT,
                 limit=1000, attempts=3, opener=archive.request, sleep=time.sleep, progress=None):
    """Collect all listed batches for one reset, or every currently listed reset.

    Published backups are the durable checkpoint; reused objects are rechecked
    against upstream bytes. An incomplete object is
    retried from byte zero; neither existing backups nor abandoned locks are
    removed automatically.
    """
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError("download limit must be positive")
    if type(max_decoded_bytes) is not int or max_decoded_bytes < 12:
        raise ValueError("decoded byte limit must be at least 12")
    options = dict(limit=limit, attempts=attempts, opener=opener, sleep=sleep)
    if progress is not None:
        progress.publish("discovering")
    dates = ([archive.backref.validate_reset_date(reset)] if reset is not None else
             sorted(row["reset_date"] for row in archive.all_entries(**options)))
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    root = root.resolve(strict=True)
    report = {"downloaded": 0, "reused": 0, "failed": 0, "resets": {}}
    unlisted = len(dates)
    listed = 0

    def publish(phase, reset=None):
        if progress is not None:
            progress.publish(phase, listed=listed, downloaded=report["downloaded"],
                             reused=report["reused"], failed=report["failed"],
                             unlisted_resets=unlisted, reset=reset)

    for date in dates:
        publish("listing", date)
        summary = {"listed": 0, "downloaded": 0, "reused": 0, "failed": 0, "errors": []}
        report["resets"][date] = summary
        # Exhaust pagination before collecting this reset; never mistake a
        # partial listing for a successful, complete run.
        entries = archive.all_entries(date, **options)
        summary["listed"] = len(entries)
        listed += len(entries)
        unlisted -= 1
        publish("processing", date)
        for entry in sorted(entries, key=lambda row: (row["first"], row["last"], row["key"])):
            relative = entry["key"]
            size = entry["size_bytes"]
            try:
                if size > max_bytes:
                    raise ValueError("listed object exceeds download limit")
                result = archive.collect(date, relative, root, max_bytes, opener,
                                         attempts=attempts, max_decoded_bytes=max_decoded_bytes,
                                         sleep=sleep, recheck_existing=True, expected_size=size)
                status = "reused" if result.get("reused") else "downloaded"
            except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException) as exc:
                status = "failed"
                summary["errors"].append({"key": relative, "error": str(exc)})
            summary[status] += 1
            report[status] += 1
            publish("processing", date)
    publish("finished")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--reset", help="Collect one reset date")
    scope.add_argument("--all", action="store_true", help="Collect every listed reset, including the newest")
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=1000, help="S3 listing page size")
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--progress-file", type=Path, help="Private absolute path for live bulk progress snapshots")
    parser.add_argument("--max-bytes", type=int, default=1024**3)
    parser.add_argument("--max-decoded-bytes", type=int, default=archive.DEFAULT_DECODED_LIMIT)
    args = parser.parse_args(argv)
    progress = None
    try:
        progress = Progress(args.progress_file) if args.progress_file else None
        report = collect_bulk(args.archive, args.reset, max_bytes=args.max_bytes,
                              max_decoded_bytes=args.max_decoded_bytes,
                              limit=args.limit, attempts=args.attempts, progress=progress)
    except (OSError, ValueError, TypeError, ET.ParseError, http.client.HTTPException) as exc:
        if progress is not None:
            progress.interrupt()
        parser.exit(1, f"error: {exc}\n")
    except KeyboardInterrupt:
        if progress is not None:
            progress.interrupt()
        raise
    print(json.dumps(report, indent=2))
    return int(bool(report["failed"]))


if __name__ == "__main__":
    sys.exit(main())
