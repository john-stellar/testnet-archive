#!/usr/bin/env python3
"""Verify reset-specific backups against an independently pinned digest catalog."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import hashlib
import json
import sys
from pathlib import Path

import testnet_archive as archive
import testnet_backref as backref

SCHEMA = "stellar-testnet-archive-pins-v1"
MAX_CATALOG_BYTES = 64 * 1024 * 1024


def load_pins(path, expected_sha256):
    expected = backref.validate_digest(expected_sha256)
    with Path(path).open("rb") as source:
        raw = source.read(MAX_CATALOG_BYTES + 1)
    if len(raw) > MAX_CATALOG_BYTES:
        raise ValueError("pin catalog exceeds size limit")
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("pin catalog does not match independent SHA-256")
    catalog = json.loads(raw.decode("utf-8"), object_pairs_hook=backref.unique_keys)
    if (not isinstance(catalog, dict) or set(catalog) != {"schema", "entries"}
            or catalog["schema"] != SCHEMA or not isinstance(catalog["entries"], list)
            or not catalog["entries"]):
        raise ValueError("expected a nonempty v1 pin catalog")
    pins = {}
    for entry in catalog["entries"]:
        if not isinstance(entry, dict) or set(entry) != {
            "reset_date", "key", "artifact_sha256", "manifest_sha256"
        }:
            raise ValueError("invalid pin entry")
        reset, key = entry["reset_date"], entry["key"]
        archive.object_key(reset, key)
        identity = (reset, key)
        if identity in pins:
            raise ValueError("duplicate reset and object key in pin catalog")
        pins[identity] = (
            backref.validate_digest(entry["artifact_sha256"]),
            backref.validate_digest(entry["manifest_sha256"]),
        )
    return pins


def verify_preserved_pins(previous, current):
    """Require every previously retained reset/key and both exact digests."""
    for identity, digests in sorted(previous.items()):
        reset, key = identity
        if identity not in current:
            raise ValueError(f"previously pinned artifact missing: {reset}/{key}")
        if current[identity] != digests:
            raise ValueError(f"previously pinned digests changed: {reset}/{key}")


def backup_paths(reset, key):
    relative = Path(key)
    folder = Path(reset) / relative.parent / (relative.name + ".backup")
    return folder / relative.name, folder / (relative.name + ".backref.json")


def checked_file(root, relative):
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("symlink in pinned backup path")
    if not current.is_file():
        raise ValueError("pinned file missing or not a regular file")
    return current


def verify_catalog(root, catalog_path, expected_sha256, *,
                   previous_catalog_path=None, previous_sha256=None):
    """Verify exactly the pinned set; unlisted manifests are failures, not evidence."""
    root = Path(root)
    if not root.is_dir():
        raise ValueError("archive directory does not exist")
    root = root.resolve(strict=True)
    pins = load_pins(catalog_path, expected_sha256)
    if (previous_catalog_path is None) != (previous_sha256 is None):
        raise ValueError("previous catalog and independent SHA-256 must be supplied together")
    if previous_catalog_path is not None:
        previous = load_pins(previous_catalog_path, previous_sha256)
        verify_preserved_pins(previous, pins)
    results = []
    expected_paths = set()
    for (reset, key), (artifact_pin, manifest_pin) in sorted(pins.items()):
        object_name, first, last = archive.object_key(reset, key)
        artifact_path, manifest_path = backup_paths(reset, key)
        expected_paths.add(manifest_path)
        row = {"reset_date": reset, "key": key, "status": "failed"}
        try:
            artifact = checked_file(root, artifact_path)
            manifest = checked_file(root, manifest_path)
            if manifest.stat().st_size > archive.MAX_MANIFEST_BYTES:
                raise ValueError("manifest exceeds size limit")
            record = backref.verify(artifact, manifest, artifact_pin, manifest_pin)
            if (record["reset_date"] != reset
                    or record["source_uri"] != "s3://aws-public-blockchain/" + object_name
                    or record["artifact_name"] != artifact.name
                    or record["ledger_range"] != {"first": first, "last": last}):
                raise ValueError("pinned manifest identity does not match reset and object key")
            row.update(status="pinned-byte-match", artifact_sha256=artifact_pin,
                       manifest_sha256=manifest_pin)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            row["error"] = str(exc)
        results.append(row)
    for path in sorted(root.rglob("*.backref.json")):
        relative = path.relative_to(root)
        if any(".partial-" in part for part in relative.parts[:-1]):
            continue
        if relative not in expected_paths:
            results.append({"manifest": relative.as_posix(), "status": "failed",
                            "error": "manifest has no independent pin"})
    return {
        "scope": "Pinned compressed bytes and manifest metadata only; not decoded or consensus-authenticated.",
        "catalog_sha256": backref.validate_digest(expected_sha256),
        "results": results,
        "failed": sum(row["status"] == "failed" for row in results),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--pins", type=Path, required=True)
    parser.add_argument("--expected-pins-sha256", required=True,
                        help="Exact catalog SHA-256 obtained independently of the archive")
    parser.add_argument("--previous-pins", type=Path,
                        help="Independently retained pre-import catalog")
    parser.add_argument("--expected-previous-pins-sha256",
                        help="Independent SHA-256 of the pre-import catalog")
    args = parser.parse_args()
    try:
        report = verify_catalog(
            args.archive, args.pins, args.expected_pins_sha256,
            previous_catalog_path=args.previous_pins,
            previous_sha256=args.expected_previous_pins_sha256,
        )
        print(json.dumps(report, indent=2))
        return 1 if report["failed"] else 0
    except (OSError, ValueError, TypeError) as exc:
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
