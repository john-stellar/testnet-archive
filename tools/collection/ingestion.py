"""Reusable collection operations for bulk, scheduled, and queued ingestion.

The caller owns scheduling, locks for whole jobs, CLI output, and exit status.
Object publication and per-object locks remain in testnet_archive.collect.
"""

import http.client
import os
import time
from pathlib import Path

import testnet_archive as archive
from datalake_discovery import is_transient_failure
from import_history import record_bulk_job


def collect_listed_object(root, reset, relative, size, max_bytes,
                          max_decoded_bytes, *, opener=archive.request,
                          attempts=3, sleep=time.sleep, reuse_existing=False):
    """Collect or recheck one listed object with the original size and limits."""
    if size > max_bytes:
        raise ValueError("listed object exceeds download limit")
    options = {"reuse_existing": True} if reuse_existing else {}
    return archive.collect(reset, relative, root, max_bytes, opener,
                           attempts=attempts, max_decoded_bytes=max_decoded_bytes,
                           sleep=sleep, recheck_existing=True, expected_size=size, **options)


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
                result = collect_listed_object(root, date, relative, size, max_bytes,
                                               max_decoded_bytes, opener=opener,
                                               attempts=attempts, sleep=sleep)
                status = "reused" if result.get("reused") else "downloaded"
            except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException) as exc:
                status = "failed"
                summary["errors"].append({"key": relative, "error": str(exc),
                                          "retryable": is_transient_failure(exc)})
            summary[status] += 1
            report[status] += 1
            publish("processing", date)
    publish("finished")
    return report


def collect_missing(root, max_batches, max_bytes, max_decoded_bytes, *, resets=None, authorized_resets=()):
    """Resume by exact reset-specific backup path; never replace a backup.

    Explicit reset selection limits listings; only authorized dates can download.
    With no selection all resets are observed, and without authorization no
    downloads occur. Existing backups are never replaced.
    """
    if max_batches < 1:
        raise ValueError("max-batches must be positive")
    authorized = {archive.backref.validate_reset_date(date) for date in authorized_resets}
    if resets is None:
        inventories = [archive.inventory()]
    else:
        dates = sorted({archive.backref.validate_reset_date(date) for date in resets})
        if not dates:
            raise ValueError("select at least one reset")
        inventories = [archive.inventory(reset=date) for date in dates]
    selected = {reset: data for inventory in inventories
                for reset, data in inventory["resets"].items()}
    if resets is not None:
        selected = {reset: data for reset, data in selected.items() if reset in dates}
    report = {"collected": [], "existing": 0, "deferred": 0,
              "awaiting_authorization": sorted(set(selected) - authorized)}
    for reset, data in sorted(selected.items()):
        if reset not in authorized:
            continue
        for entry in sorted(data["batches"], key=lambda row: (row["first"], row["key"])):
            key = entry["key"]
            location = archive.backup_path(reset, key)
            folder = root / location
            if os.path.lexists(folder):
                manifest = folder / (Path(key).name + ".backref.json")
                if (not folder.is_dir() or not manifest.is_file()
                        or any((root / parent).is_symlink()
                               for parent in (location, *location.parents)
                               if parent != Path("."))
                        or manifest.is_symlink()):
                    raise ValueError(f"existing backup requires inspection: {folder}")
                report["existing"] += 1
                continue
            if len(report["collected"]) >= max_batches:
                report["deferred"] += 1
                continue
            report["collected"].append(
                archive.collect(reset, key, root, max_bytes,
                                max_decoded_bytes=max_decoded_bytes))
    return report


def collect_object(root, obj, max_bytes, max_decoded_bytes, opener=archive.request, *,
                   reuse_existing=False):
    reset, key, size = obj["reset_date"], obj["object_key"], obj["size_bytes"]
    prefix = archive.PREFIX + reset + "/"
    if not key.startswith(prefix) or not 0 < size <= max_bytes:
        raise ValueError("Invalid source object or size limit exceeded")
    relative = key[len(prefix):]
    _, first, last = archive.object_key(reset, relative)
    if (first, last) != (obj["first_ledger"], obj["last_ledger"]):
        raise ValueError("Source object bounds changed")
    options = {"reuse_existing": True} if reuse_existing else {}
    return collect_listed_object(root, reset, relative, size, max_bytes,
                                 max_decoded_bytes, opener=opener, **options)
