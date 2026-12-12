#!/usr/bin/env python3
"""Check a downloaded compressed artifact against an independent archive pin."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import json
from pathlib import Path
import sys

from tools.archive.pins import load_pins
import testnet_archive as archive
import testnet_backref as backref


def verify_download(artifact, reset, key, catalog_path, expected_catalog_sha256):
    """Hash the saved file without trusting the download origin or its metadata."""
    archive.object_key(reset, key)
    pins = load_pins(catalog_path, expected_catalog_sha256)
    identity = (reset, key)
    if identity not in pins:
        raise ValueError("no independent pin for this reset and object key")
    expected, _ = pins[identity]
    size, actual = backref.fingerprint(artifact)
    matched = size > 0 and actual == expected
    return {
        "reset_date": reset,
        "key": key,
        "catalog_sha256": backref.validate_digest(expected_catalog_sha256),
        "expected_artifact_sha256": expected,
        "actual_artifact_sha256": actual,
        "size_bytes": size,
        "status": "pinned-byte-match" if matched else "failed",
        "scope": "Downloaded compressed bytes only; not XDR or consensus authenticity.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("--reset-date", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--pins", type=Path, required=True)
    parser.add_argument("--expected-pins-sha256", required=True,
                        help="Catalog SHA-256 obtained through an independent channel")
    args = parser.parse_args()
    try:
        report = verify_download(args.artifact, args.reset_date, args.key,
                                 args.pins, args.expected_pins_sha256)
        print(json.dumps(report, indent=2))
        return 0 if report["status"] == "pinned-byte-match" else 1
    except (OSError, ValueError, TypeError) as exc:
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
