#!/usr/bin/env python3
"""Copy a pinned archive into a new local recovery or replication directory."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[1]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import importlib.util
import json
import shutil
import sys
from pathlib import Path

from object_storage import LocalObjectStorage, copy_objects

# Reuse the existing verifier and its reset-specific path rules.
spec = importlib.util.spec_from_file_location(
    "archive_pins", (Path(__file__).resolve().parents[0] / "archive/archive-pins.py"))
pins = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pins)


def replicate(source, destination, catalog, expected_sha256):
    source = Path(source).resolve(strict=True)
    if not source.is_dir():
        raise ValueError("source must be an archive directory")
    destination = Path(destination)
    # Resolve the parent, not an existing destination symlink.
    destination = destination.parent.resolve(strict=True) / destination.name
    if destination == source or source in destination.parents:
        raise ValueError("destination must be outside the source archive")
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("destination already exists")
    entries = pins.load_pins(catalog, expected_sha256)
    if pins.verify_catalog(source, catalog, expected_sha256)["failed"]:
        raise ValueError("source failed independent pin verification")

    # Exclusive creation: never merge into or overwrite an existing archive.
    destination.mkdir(mode=0o700)
    try:
        keys = (relative.as_posix()
                for reset, key in sorted(entries)
                for relative in pins.backup_paths(reset, key))
        copy_objects(LocalObjectStorage(source), LocalObjectStorage(destination), keys)
        report = pins.verify_catalog(destination, catalog, expected_sha256)
        if report["failed"]:
            raise ValueError("destination failed independent pin verification")
        return {"destination": str(destination), **report}
    except BaseException:
        # Only remove the directory created by this invocation.
        shutil.rmtree(destination)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path,
                        help="New directory under an existing, trusted parent")
    parser.add_argument("--pins", type=Path, required=True)
    parser.add_argument("--expected-pins-sha256", required=True)
    args = parser.parse_args()
    try:
        report = replicate(args.source, args.destination, args.pins,
                           args.expected_pins_sha256)
        print(json.dumps(report, indent=2))
        return 0
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
