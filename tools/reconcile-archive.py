#!/usr/bin/env python3
"""Reconcile checkpointed import jobs with immutable archive storage."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[1]))
import tools as _tools  # Configure grouped tool imports.

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

import testnet_archive as archive
from object_storage import LocalObjectStorage, validate_key


def checkpointed_objects(database):
    """Read one database snapshot; planned but unfinished imports are not records."""
    uri = Path(database).resolve().as_uri() + "?mode=ro"
    expected = {}
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("BEGIN")
        for job, raw, total, completed in db.execute(
                "SELECT id, objects, total_objects, next_object FROM import_jobs ORDER BY id"):
            rows = json.loads(raw, object_pairs_hook=archive.backref.unique_keys)
            if (not isinstance(rows, list) or type(total) is not int
                    or type(completed) is not int or total != len(rows)
                    or not 0 <= completed <= total or total <= 0):
                raise ValueError(f"Invalid checkpoint in job {job}")
            for row in rows[:completed]:
                reset, key, size = row["reset_date"], row["object_key"], row["size_bytes"]
                prefix = archive.PREFIX + archive.backref.validate_reset_date(reset) + "/"
                if not isinstance(key, str) or not key.startswith(prefix):
                    raise ValueError(f"Invalid source key in job {job}")
                relative = key[len(prefix):]
                _, first, last = archive.object_key(reset, relative)
                if (type(size) is not int or size <= 0
                        or type(row["first_ledger"]) is not int
                        or type(row["last_ledger"]) is not int
                        or (first, last) != (row["first_ledger"], row["last_ledger"])):
                    raise ValueError(f"Invalid object metadata in job {job}")
                folder = archive.backup_path(reset, relative)
                name = Path(relative).name
                artifact = (folder / name).as_posix()
                manifest = (folder / (name + ".backref.json")).as_posix()
                entry = expected.setdefault(artifact, {
                    "manifest": manifest, "size_bytes": set(), "jobs": set(),
                })
                entry["size_bytes"].add(size)
                entry["jobs"].add(job)
    return expected


def reconcile(database, storage):
    """Compare a complete listing to checkpointed records without changing either."""
    expected = checkpointed_objects(database)
    actual = {}
    for info in storage.list():
        key = validate_key(info.key)
        if key in actual or type(info.size_bytes) is not int or info.size_bytes < 0:
            raise ValueError("Invalid or duplicate storage listing entry")
        actual[key] = info.size_bytes

    problems = []
    known = set()
    for artifact, entry in sorted(expected.items()):
        manifest = entry["manifest"]
        sizes = sorted(entry["size_bytes"])
        known.update((artifact, manifest))
        issues = []
        if len(sizes) != 1:
            issues.append("conflicting_database_sizes")
        if artifact not in actual:
            issues.append("missing_artifact")
        elif actual[artifact] not in sizes:
            issues.append("artifact_size_mismatch")
        if manifest not in actual:
            issues.append("missing_manifest")
        elif not 0 < actual[manifest] <= archive.MAX_MANIFEST_BYTES:
            issues.append("invalid_manifest_size")
        if issues:
            problems.append({
                "artifact": artifact, "manifest": manifest, "issues": issues,
                "expected_sizes": sizes, "stored_size": actual.get(artifact),
                "jobs": sorted(entry["jobs"]),
            })

    untracked = sorted(set(actual) - known)
    return {
        "scope": "Checkpointed import-job records and complete storage listing; "
                 "presence and size only, not byte integrity or consensus. "
                 "Untracked objects may be legitimate manual imports.",
        "checkpointed_batches": len(expected),
        "stored_objects": len(actual),
        "matching_batches": len(expected) - len(problems),
        "problems": problems,
        "untracked_objects": untracked,
        "clean": not problems and not untracked,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True,
                        help="Existing import-job SQLite database")
    parser.add_argument("--archive", type=Path, required=True,
                        help="Existing dedicated archive storage directory")
    args = parser.parse_args(argv)
    try:
        report = reconcile(args.database, LocalObjectStorage(args.archive))
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
        parser.exit(2, f"Reconciliation unavailable: {exc}\n")
    print(json.dumps(report, indent=2))
    return int(not report["clean"])


if __name__ == "__main__":
    raise SystemExit(main())
