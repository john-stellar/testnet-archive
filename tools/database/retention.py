"""Plan and safely prune local PostgreSQL backups after copy verification."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import argparse


DAILY_DAYS = 35
MONTHLY_MONTHS = 12
SNAPSHOT_NAME = re.compile(r"^(\d{8}T\d{6}Z)-([0-9a-f]{32})$")


def _private_directory(path, label):
    path = Path(path)
    if path.is_symlink():
        raise ValueError(f"{label} must not be a symlink")
    info = path.stat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) & 0o077):
        raise ValueError(f"{label} must be a private operator-owned directory")
    return path.resolve(strict=True)


@contextmanager
def _backup_lock(root):
    fd = os.open(root / ".backup.lock",
                 os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    stream = os.fdopen(fd, "r+")
    try:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) & 0o077):
            raise ValueError("Backup lock must be a private operator-owned file")
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        stream.close()


def _read_snapshot(directory):
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError(f"Snapshot is not a regular directory: {directory.name}")
    info = directory.stat()
    if (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077):
        raise ValueError(f"Snapshot directory is not private: {directory.name}")
    entries = {entry.name for entry in directory.iterdir()}
    if entries != {"archive.dump", "manifest.json"}:
        raise ValueError(f"Unexpected snapshot contents: {directory.name}")

    dump = directory / "archive.dump"
    manifest_path = directory / "manifest.json"
    for path in (dump, manifest_path):
        if path.is_symlink():
            raise ValueError(f"Snapshot file is a symlink: {directory.name}/{path.name}")
        info = path.stat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) & 0o077):
            raise ValueError(f"Snapshot file is not private: {directory.name}/{path.name}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("filename") != "archive.dump":
        raise ValueError(f"Invalid snapshot manifest: {directory.name}")
    size = manifest.get("size_bytes")
    digest = manifest.get("sha256")
    if (isinstance(size, bool) or not isinstance(size, int) or size <= 0
            or not isinstance(digest, str)
            or not re.fullmatch(r"[0-9a-f]{64}", digest)):
        raise ValueError(f"Invalid snapshot integrity fields: {directory.name}")

    hasher = hashlib.sha256()
    actual_size = 0
    with dump.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            actual_size += len(chunk)
            hasher.update(chunk)
    if actual_size != size or hasher.hexdigest() != digest:
        raise ValueError(f"Snapshot integrity check failed: {directory.name}")
    return manifest


def _load_snapshots(root):
    snapshots = []
    for directory in root.iterdir():
        match = SNAPSHOT_NAME.fullmatch(directory.name)
        if not match:
            continue
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError(f"Invalid snapshot path: {directory.name}")
        timestamp = datetime.strptime(
            match.group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        manifest = _read_snapshot(directory)
        snapshots.append({
            "name": directory.name,
            "timestamp": timestamp,
            "manifest": manifest,
        })
    return sorted(snapshots, key=lambda item: (item["timestamp"], item["name"]))


def _month_keys(now):
    keys = set()
    for offset in range(MONTHLY_MONTHS):
        index = now.year * 12 + now.month - 1 - offset
        keys.add((index // 12, index % 12 + 1))
    return keys


def _build_plan(root, copy_root, now):
    snapshots = _load_snapshots(root)
    keep = set()
    daily_start = now.date() - timedelta(days=DAILY_DAYS - 1)
    monthly_keys = _month_keys(now)
    newest_by_day = {}
    newest_by_month = {}

    for snapshot in snapshots:
        timestamp = snapshot["timestamp"]
        if timestamp.date() >= daily_start:
            key = timestamp.date()
            current = newest_by_day.get(key)
            if current is None or timestamp > current["timestamp"]:
                newest_by_day[key] = snapshot
        month = (timestamp.year, timestamp.month)
        if month in monthly_keys:
            current = newest_by_month.get(month)
            if current is None or timestamp > current["timestamp"]:
                newest_by_month[month] = snapshot

    keep.update(item["name"] for item in newest_by_day.values())
    keep.update(item["name"] for item in newest_by_month.values())
    if snapshots:
        keep.add(snapshots[-1]["name"])

    eligible = [item for item in snapshots if item["name"] not in keep]
    prune = []
    blocked = []
    for snapshot in eligible:
        name = snapshot["name"]
        if copy_root is None:
            blocked.append({"snapshot": name, "reason": "independent-copy-root-not-supplied"})
            continue
        copy_directory = copy_root / name
        if not os.path.lexists(copy_directory):
            blocked.append({"snapshot": name, "reason": "independent-copy-missing"})
            continue
        copy_manifest = _read_snapshot(copy_directory)
        if copy_manifest != snapshot["manifest"]:
            raise ValueError(f"Independent copy manifest does not match: {name}")
        prune.append(name)

    return {
        "policy": {
            "daily_utc_days": DAILY_DAYS,
            "monthly_utc_months": MONTHLY_MONTHS,
        },
        "keep": sorted(keep),
        "eligible": [item["name"] for item in eligible],
        "prune": prune,
        "blocked": blocked,
        "deleted": [],
    }


def prune_backups(root, verified_copy_root=None, *, apply=False, now=None):
    """Return a retention plan; delete local copies only with explicit approval.

    A matching independently stored snapshot, manifest, size, and digest are
    required before a local snapshot becomes eligible for deletion.
    """
    if type(apply) is not bool:
        raise ValueError("Apply must be a boolean")
    if apply and verified_copy_root is None:
        raise ValueError("Apply requires an independently verified copy root")
    if now is None:
        now = datetime.now(timezone.utc)
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError("Retention planning requires a timezone-aware timestamp")
    now = now.astimezone(timezone.utc)

    root = _private_directory(root, "Backup root")
    copy_root = None
    if verified_copy_root is not None:
        copy_root = _private_directory(verified_copy_root, "Verified-copy root")
        if (copy_root == root or copy_root.is_relative_to(root)
                or root.is_relative_to(copy_root)):
            raise ValueError("Verified-copy root must be separate from the backup root")

    with _backup_lock(root):
        report = _build_plan(root, copy_root, now)
        if apply:
            for name in report["prune"]:
                shutil.rmtree(root / name)
                sync_directory(root)
            report["deleted"] = list(report["prune"])
            report["prune"] = []
    return report


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup-root", type=Path, required=True)
    parser.add_argument("--verified-copy-root", type=Path)
    parser.add_argument("--apply", action="store_true",
                        help="Delete eligible local snapshots after copy verification")
    args = parser.parse_args(argv)
    try:
        report = prune_backups(args.backup_root, args.verified_copy_root,
                               apply=args.apply)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Backup retention failed: {exc}\n")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
