#!/usr/bin/env python3
"""Run bounded collection or a full integrity audit on a persistent Linux host."""

import argparse
import fcntl
import json
import os
from pathlib import Path

import testnet_archive as archive


def collect_missing(root, max_batches, max_bytes, max_decoded_bytes):
    """Resume by exact reset-specific backup path; never replace a backup."""
    if max_batches < 1:
        raise ValueError("max-batches must be positive")
    report = {"collected": [], "existing": 0, "deferred": 0}
    inventory = archive.inventory()
    for reset, data in sorted(inventory["resets"].items()):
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


def run(args):
    root = args.archive
    root.mkdir(parents=True, exist_ok=True)
    # Both scheduled modes share the lock. The kernel releases it on exit,
    # including a crash; individual collection reservations remain unchanged.
    with (root / ".scheduled.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.mode == "collect":
            report = collect_missing(root, args.max_batches, args.max_bytes,
                                     args.max_decoded_bytes)
            print(json.dumps(report, indent=2))
            return 0
        report = archive.audit(root, verify_hash_chain=True,
                               max_decoded_bytes=args.max_decoded_bytes)
        print(json.dumps(report, indent=2))
        return 1 if report["failed"] or not report["results"] else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("collect", "audit"))
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--max-batches", type=int, default=100)
    parser.add_argument("--max-bytes", type=int, default=1024**3)
    parser.add_argument("--max-decoded-bytes", type=int, default=archive.DEFAULT_DECODED_LIMIT)
    args = parser.parse_args()
    if min(args.max_batches, args.max_bytes, args.max_decoded_bytes) < 1:
        parser.error("limits must be positive")
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
