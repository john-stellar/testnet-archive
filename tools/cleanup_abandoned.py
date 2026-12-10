#!/usr/bin/env python3
"""Inspect or remove abandoned archive staging data during maintenance."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[1]))
import tools as _tools  # Configure grouped tool imports.

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import time

from datalake_discovery import object_key
from object_storage import validate_key

DEFAULT_AGE_HOURS = 24
SUFFIX = r"[a-z0-9_]{8}"
PARTIAL = re.compile(r"\.(.+)\.partial-(" + SUFFIX + r")$")
RESERVATION = re.compile(r"\.(.+)\.lock$")
OBJECT_STAGE = re.compile(r"\.object-stage-" + SUFFIX + r"$")
DATABASE_STAGE = re.compile(r"\.incomplete-" + SUFFIX + r"$")


def cutoff(age_hours):
    if type(age_hours) is not int or not 1 <= age_hours <= 8760:
        raise ValueError("Age must be between 1 and 8760 hours")
    return time.time() - age_hours * 3600


def require_quiescence(apply, writers_stopped):
    if apply and not writers_stopped:
        raise ValueError("Stop all writers and confirm --writers-stopped before applying")


@contextmanager
def maintenance_lock(root, mode, apply):
    # These locks also protect scheduled collectors and database backups.
    # Direct collectors and object-storage writers must still be stopped.
    name = {"archive": ".scheduled.lock", "database": ".backup.lock"}.get(mode)
    if not apply or name is None:
        yield
        return
    fd = os.open(root / name, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW |
                 os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "r+") as lock:
        if not stat.S_ISREG(os.fstat(lock.fileno()).st_mode):
            raise ValueError("Unsafe maintenance lock")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def old_regular(path, before, *, directory=False):
    info = path.lstat()
    return (info.st_mtime < before and
            (stat.S_ISDIR(info.st_mode) if directory else
             stat.S_ISREG(info.st_mode) and info.st_nlink == 1))


def stage_files(path, allowed, before):
    """Only remove known regular children; never recurse into a stage."""
    if not old_regular(path, before, directory=True):
        return None
    children = sorted(path.iterdir())
    if any(child.name not in allowed or not old_regular(child, before)
           for child in children):
        return None
    return children


def archive_identity(root, parent, name):
    parts = parent.relative_to(root).parts
    if not 1 <= len(parts) <= 2:
        return False
    try:
        object_key(parts[0], "/".join((*parts[1:], name)))
    except ValueError:
        return False
    return True


def local_cleanup(root, mode, *, age_hours=DEFAULT_AGE_HOURS, apply=False,
                  writers_stopped=False):
    require_quiescence(apply, writers_stopped)
    before = cutoff(age_hours)
    root = Path(root)
    if root.is_symlink():
        raise ValueError("Cleanup root must not be a symlink")
    root = root.resolve(strict=True)
    if not root.is_dir() or mode not in ("archive", "objects", "database"):
        raise ValueError("Invalid cleanup root or mode")

    report = []

    def remove(path, children=None):
        report.append(path.relative_to(root).as_posix())
        if apply:
            if children is None:
                path.unlink()
            else:
                for child in children:
                    child.unlink()
                path.rmdir()

    def walk_error(error):
        raise error

    with maintenance_lock(root, mode, apply):
        for directory, dirs, files in os.walk(root, topdown=True, onerror=walk_error,
                                              followlinks=False):
            parent = Path(directory)
            # Never enter hidden directories, backups, or symlinked directories.
            # Inspect recognized staging directories only at their expected depth.
            visible = []
            pending = []
            for name in sorted(dirs):
                path = parent / name
                if path.is_symlink():
                    continue
                if mode == "archive":
                    match = PARTIAL.fullmatch(name)
                    if match and archive_identity(root, parent, match[1]):
                        children = stage_files(path, {match[1], match[1] + ".backref.json"},
                                               before)
                        if children is not None:
                            remove(path, children)
                        else:
                            pending.append(match[1])
                        continue
                elif mode == "database" and parent == root and DATABASE_STAGE.fullmatch(name):
                    children = stage_files(path, {"archive.dump", "manifest.json"}, before)
                    if children is not None:
                        remove(path, children)
                    continue
                if not name.startswith(".") and not name.endswith(".backup"):
                    visible.append(name)
            if mode == "archive":
                for name in sorted(dirs):
                    match = RESERVATION.fullmatch(name)
                    if not match or not archive_identity(root, parent, match[1]):
                        continue
                    path = parent / name
                    # A suspicious or young stage blocks reservation removal,
                    # including a symlink or other non-directory lookalike.
                    if match[1] in pending or any(
                        item.name.startswith("." + match[1] + ".partial-")
                        and item.relative_to(root).as_posix() not in report
                        for item in parent.iterdir()
                    ):
                        continue
                    if old_regular(path, before, directory=True) and not any(path.iterdir()):
                        remove(path, [])
            if mode == "objects":
                for name in sorted(files):
                    path = parent / name
                    if OBJECT_STAGE.fullmatch(name) and old_regular(path, before):
                        remove(path)
            # Database stages are only direct children; archive paths are at
            # most reset/partition. Object storage permits deeper visible keys.
            depth = len(parent.relative_to(root).parts)
            dirs[:] = (visible if mode == "objects" or
                       (mode == "archive" and depth < 2) else [])
    return {"applied": apply, "paths": report}


def multipart_cleanup(client, bucket, prefix, owner, *, age_hours=DEFAULT_AGE_HOURS,
                      apply=False, writers_stopped=False):
    require_quiescence(apply, writers_stopped)
    before = datetime.fromtimestamp(cutoff(age_hours), timezone.utc)
    if not isinstance(prefix, str) or not prefix.endswith("/") or prefix == "/":
        raise ValueError("Require an explicit nonempty slash-terminated S3 prefix")
    validate_key(prefix[:-1])
    if not re.fullmatch(r"[0-9]{12}", owner):
        raise ValueError("Require the expected AWS account ID")
    scope = {"Bucket": bucket, "ExpectedBucketOwner": owner}
    candidates = []
    seen = set()
    paginator = client.get_paginator("list_multipart_uploads")
    # Finish listing before any abort; a failed page never causes partial cleanup.
    for page in paginator.paginate(**scope, Prefix=prefix):
        for upload in page.get("Uploads", []):
            key, upload_id, started = upload["Key"], upload["UploadId"], upload["Initiated"]
            if not key.startswith(prefix) or not upload_id or started.utcoffset() is None:
                raise ValueError("Unexpected multipart listing entry")
            identity = (key, upload_id)
            if identity in seen:
                raise ValueError("Repeated multipart upload")
            seen.add(identity)
            if started < before:
                candidates.append(identity)
    if apply:
        for key, upload_id in candidates:
            # Abort only the exact incomplete upload, never a completed object.
            client.abort_multipart_upload(**scope, Key=key, UploadId=upload_id)
    return {"applied": apply, "uploads": [
        {"key": key, "upload_id": upload_id} for key, upload_id in candidates]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("archive", "objects", "database", "s3"))
    parser.add_argument("--root", type=Path)
    parser.add_argument("--bucket")
    parser.add_argument("--prefix")
    parser.add_argument("--expected-owner")
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--age-hours", type=int, default=DEFAULT_AGE_HOURS)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--writers-stopped", action="store_true")
    args = parser.parse_args(argv)
    options = dict(age_hours=args.age_hours, apply=args.apply,
                   writers_stopped=args.writers_stopped)
    try:
        require_quiescence(args.apply, args.writers_stopped)
        cutoff(args.age_hours)
        if args.mode == "s3":
            if args.root or not all((args.bucket, args.prefix, args.expected_owner)):
                parser.error("S3 requires --bucket, --prefix, and --expected-owner")
            import boto3
            from botocore.config import Config
            client = boto3.client("s3", region_name=args.region, verify=True,
                                  config=Config(ignore_configured_endpoint_urls=True))
            report = multipart_cleanup(client, args.bucket, args.prefix,
                                       args.expected_owner, **options)
        else:
            if not args.root or any((args.bucket, args.prefix, args.expected_owner)):
                parser.error("Local cleanup requires --root only")
            report = local_cleanup(args.root, args.mode, **options)
    except (OSError, ValueError) as error:
        parser.exit(1, "Cleanup failed: " + str(error) + "\n")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
