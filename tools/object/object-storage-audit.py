#!/usr/bin/env python3
"""Read-only integrity audit of independently pinned archive objects."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path

from botocore.exceptions import BotoCoreError, ClientError
from object_storage import COPY_BUFFER, LocalObjectStorage, validate_key

spec = importlib.util.spec_from_file_location(
    "archive_pins", (Path(__file__).resolve().parents[1] / "archive/archive-pins.py"))
pins = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pins)


def audit_objects(storage, catalog_path, expected_sha256):
    """Read every pinned object, ignoring provider ETags; never repair or write."""
    started = datetime.now(timezone.utc).isoformat()
    catalog = pins.load_pins(catalog_path, expected_sha256)
    expected = {}
    for (reset, key), digests in catalog.items():
        for path, digest in zip(pins.backup_paths(reset, key), digests):
            expected[validate_key(path.as_posix())] = digest

    # Materialize only the expected inventory plus anomaly reports. An
    # incomplete listing must raise, never produce a successful audit.
    listed = {}
    results = []
    for info in storage.list():
        key = validate_key(info.key)
        if key not in expected:
            results.append({"key": key, "status": "failed",
                            "error": "object has no independent pin"})
        elif key in listed:
            results.append({"key": key, "status": "failed",
                            "error": "duplicate listing entry"})
        else:
            listed[key] = info.size_bytes

    for key, digest in sorted(expected.items()):
        row = {"key": key, "status": "failed"}
        try:
            if key not in listed:
                raise ValueError("pinned object missing from listing")
            size = listed[key]
            if type(size) is not int or size < 0:
                raise ValueError("invalid listed object size")
            if storage.head(key).size_bytes != size:
                raise ValueError("object size differs from listing")
            count = 0
            actual = hashlib.sha256()
            with storage.open(key) as stream:
                while True:
                    chunk = stream.read(COPY_BUFFER)
                    if not isinstance(chunk, bytes):
                        raise ValueError("object stream did not return bytes")
                    if not chunk:
                        break
                    count += len(chunk)
                    if count > size:
                        raise ValueError("object exceeds listed size")
                    actual.update(chunk)
            if count != size:
                raise ValueError("object length differs from listing")
            if actual.hexdigest() != digest:
                raise ValueError("object SHA-256 differs from independent pin")
            row.update(status="pinned-byte-match", size_bytes=count,
                       sha256=digest)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            row["error"] = str(exc)
        except (BotoCoreError, ClientError) as exc:
            row["error"] = type(exc).__name__
        results.append(row)

    return {
        "scope": "Full pinned object namespace; byte integrity, not consensus authenticity",
        "started_at": started,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "catalog_sha256": expected_sha256,
        "expected_objects": len(expected),
        "results": results,
        "failed": sum(row["status"] == "failed" for row in results),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pins", type=Path, required=True)
    parser.add_argument("--expected-pins-sha256", required=True)
    parser.add_argument("--local-root", type=Path,
                        help="Audit a local object namespace instead of configured S3")
    args = parser.parse_args()
    try:
        if args.local_root is not None:
            storage = LocalObjectStorage(args.local_root)
        else:
            from storage_environment import connect_storage
            storage = connect_storage()
        report = audit_objects(storage, args.pins, args.expected_pins_sha256)
    except (OSError, ValueError, TypeError, KeyError, BotoCoreError, ClientError) as exc:
        print(json.dumps({"status": "failed", "error": type(exc).__name__}))
        return 1
    print(json.dumps(report, indent=2))
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
