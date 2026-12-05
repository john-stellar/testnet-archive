#!/usr/bin/env python3
"""Resume bulk downloads of reset-specific Galexie exports at batch boundaries."""

import argparse
import http.client
import json
import os
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from import_history import record_bulk_job
import testnet_archive as archive


def verify_existing(root, folder, reset, relative, size, max_decoded_bytes):
    """Do not trust the existence of a destination as evidence of completion."""
    name = Path(relative).name
    artifact = folder / name
    manifest = folder / (name + ".backref.json")
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("unsafe existing backup directory")
    if any(path.is_symlink() or not path.is_file() for path in (artifact, manifest)):
        raise ValueError("existing backup is incomplete or unsafe")
    if manifest.stat().st_size > archive.MAX_MANIFEST_BYTES:
        raise ValueError("existing manifest exceeds size limit")
    if artifact.stat().st_size != size:
        raise ValueError("existing backup size differs from listing")
    record = archive.backref.verify(artifact, manifest)
    archive.validate_backup_location(root, manifest, record)
    if record["reset_date"] != reset:
        raise ValueError("existing backup reset mismatch")
    _, first, last = archive.object_key(reset, relative)
    archive.validate_payload(artifact, first, last, max_decoded_bytes)


@record_bulk_job
def collect_bulk(root, reset=None, *, max_bytes=1024**3,
                 max_decoded_bytes=archive.DEFAULT_DECODED_LIMIT,
                 limit=1000, attempts=3, opener=archive.request, sleep=time.sleep):
    """Collect all listed batches for one reset, or every currently listed reset.

    Published backups are the durable checkpoint. An incomplete object is
    retried from byte zero; neither existing backups nor abandoned locks are
    removed automatically.
    """
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError("download limit must be positive")
    if type(max_decoded_bytes) is not int or max_decoded_bytes < 12:
        raise ValueError("decoded byte limit must be at least 12")
    options = dict(limit=limit, attempts=attempts, opener=opener, sleep=sleep)
    dates = ([archive.backref.validate_reset_date(reset)] if reset is not None else
             sorted(row["reset_date"] for row in archive.all_entries(**options)))
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    root = root.resolve(strict=True)
    report = {"downloaded": 0, "reused": 0, "failed": 0, "resets": {}}
    for date in dates:
        summary = {"listed": 0, "downloaded": 0, "reused": 0, "failed": 0, "errors": []}
        report["resets"][date] = summary
        # Exhaust pagination before collecting this reset; never mistake a
        # partial listing for a successful, complete run.
        entries = archive.all_entries(date, **options)
        summary["listed"] = len(entries)
        for entry in sorted(entries, key=lambda row: (row["first"], row["last"], row["key"])):
            relative = entry["key"]
            size = entry["size_bytes"]
            try:
                if size > max_bytes:
                    raise ValueError("listed object exceeds download limit")
                location = archive.backup_path(date, relative)
                parent = archive.safe_directory(root, location.parent.parts)
                folder = parent / location.name
                if os.path.lexists(folder):
                    verify_existing(root, folder, date, relative, size, max_decoded_bytes)
                    status = "reused"
                else:
                    # Ensure a changed listing/response size cannot publish an
                    # unexpected object. The collector performs its own checks
                    # and retains ownership of staging and atomic publication.
                    def checked_open(url):
                        response = opener(url)
                        try:
                            if archive.response_length(response, max_bytes) != size:
                                raise ValueError("response size differs from listing")
                            return response
                        except BaseException:
                            response.close()
                            raise

                    archive.collect(date, relative, root, max_bytes, checked_open,
                                    attempts=attempts, max_decoded_bytes=max_decoded_bytes,
                                    sleep=sleep)
                    status = "downloaded"
            except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException) as exc:
                status = "failed"
                summary["errors"].append({"key": relative, "error": str(exc)})
            summary[status] += 1
            report[status] += 1
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--reset", help="Collect one reset date")
    scope.add_argument("--all", action="store_true", help="Collect every listed reset, including the newest")
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=1000, help="S3 listing page size")
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--max-bytes", type=int, default=1024**3)
    parser.add_argument("--max-decoded-bytes", type=int, default=archive.DEFAULT_DECODED_LIMIT)
    args = parser.parse_args(argv)
    try:
        report = collect_bulk(args.archive, args.reset, max_bytes=args.max_bytes,
                              max_decoded_bytes=args.max_decoded_bytes,
                              limit=args.limit, attempts=args.attempts)
    except (OSError, ValueError, TypeError, ET.ParseError, http.client.HTTPException) as exc:
        parser.exit(1, f"error: {exc}\n")
    print(json.dumps(report, indent=2))
    return int(bool(report["failed"]))


if __name__ == "__main__":
    sys.exit(main())
