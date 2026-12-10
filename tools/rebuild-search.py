#!/usr/bin/env python3
"""Rebuild portable search indexes offline from independently pinned original exports."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[1]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import tempfile

import testnet_archive as archive
import testnet_backref as backref


def load_tool(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"),
                                                  _tools.tool_path(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pins = load_tool("archive-pins")
search = load_tool("search-index")
SCHEMA = "stellar-testnet-search-rebuild-v1"
DEFAULT_COMPRESSED_LIMIT = 1024**3


def copy_bounded(source, target, limit):
    size = 0
    with source.open("rb") as incoming, target.open("xb") as outgoing:
        while chunk := incoming.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                raise ValueError("retained file exceeds rebuild byte limit")
            outgoing.write(chunk)


def write_json(path, value):
    with path.open("x", encoding="utf-8", newline="\n") as output:
        json.dump(value, output, separators=(",", ":"), sort_keys=True)
        output.write("\n")
        archive.sync_file(output)


def rebuild(source, destination, catalog, expected_sha256, *,
            max_compressed_bytes=DEFAULT_COMPRESSED_LIMIT,
            max_decoded_bytes=archive.DEFAULT_DECODED_LIMIT):
    """Build a new candidate; never consult upstream or overwrite a prior index."""
    for limit in (max_compressed_bytes, max_decoded_bytes):
        if type(limit) is not int or limit <= 0:
            raise ValueError("rebuild byte limits must be positive integers")
    source = Path(source).resolve(strict=True)
    if not source.is_dir():
        raise ValueError("source must be an archive directory")
    destination = Path(destination)
    destination = destination.parent.resolve(strict=True) / destination.name
    if destination == source or source in destination.parents:
        raise ValueError("destination must be outside the source archive")
    entries = pins.load_pins(catalog, expected_sha256)
    # The parent must be operator-controlled, as for collection. Serialize
    # cooperating rebuilds and publish only a complete directory.
    lock = destination.parent / ("." + destination.name + ".rebuild-lock")
    lock.mkdir()
    stage = None
    try:
        if os.path.lexists(destination):
            raise FileExistsError("destination already exists")
        stage = Path(tempfile.mkdtemp(prefix="." + destination.name + ".partial-",
                                     dir=destination.parent))
        results = []
        for (reset, key), (artifact_pin, manifest_pin) in sorted(entries.items()):
            object_name, first, last = archive.object_key(reset, key)
            artifact_path, manifest_path = pins.backup_paths(reset, key)
            artifact = pins.checked_file(source, artifact_path)
            manifest = pins.checked_file(source, manifest_path)
            # Decode a private copy of exactly the bytes that were verified,
            # not a source path that could be replaced between checks.
            with tempfile.TemporaryDirectory(prefix=".batch-", dir=stage) as folder:
                staged_artifact = Path(folder) / artifact.name
                staged_manifest = Path(folder) / manifest.name
                copy_bounded(artifact, staged_artifact, max_compressed_bytes)
                copy_bounded(manifest, staged_manifest, archive.MAX_MANIFEST_BYTES)
                record = backref.verify(staged_artifact, staged_manifest,
                                        artifact_pin, manifest_pin)
                if (record["reset_date"] != reset
                        or record["source_uri"] != "s3://aws-public-blockchain/" + object_name
                        or record["artifact_name"] != artifact.name
                        or record["ledger_range"] != {"first": first, "last": last}):
                    raise ValueError("pinned manifest identity does not match reset and object key")
                index = search.build_index(staged_artifact, staged_manifest, max_decoded_bytes)
            relative = Path(reset) / (key + ".search.json")
            target = stage / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            write_json(target, index)
            results.append({
                "reset_date": reset, "key": key, "index": relative.as_posix(),
                "artifact_sha256": artifact_pin, "manifest_sha256": manifest_pin,
                "index_sha256": backref.file_digest(target),
                "ledger_count": len(index["ledgers"]),
            })
            del index
        report = {
            "schema": SCHEMA, "catalog_sha256": backref.validate_digest(expected_sha256),
            "scope": "Pinned compressed bytes and decoded ledger sequences; not consensus authentication.",
            "batch_count": len(results), "ledger_occurrences": sum(row["ledger_count"] for row in results),
            "indexes": results,
        }
        write_json(stage / "rebuild.json", report)
        for folder, _, _ in os.walk(stage, topdown=False):
            archive.sync_directory(folder)
        if os.path.lexists(destination):
            raise FileExistsError("destination already exists")
        stage.rename(destination)
        stage = None
        archive.sync_directory(destination.parent)
        return report
    finally:
        if stage is not None:
            shutil.rmtree(stage)
        lock.rmdir()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Retained local archive")
    parser.add_argument("destination", type=Path, help="New search index directory")
    parser.add_argument("--pins", type=Path, required=True)
    parser.add_argument("--expected-pins-sha256", required=True)
    parser.add_argument("--max-compressed-bytes", type=int, default=DEFAULT_COMPRESSED_LIMIT)
    parser.add_argument("--max-decoded-bytes", type=int, default=archive.DEFAULT_DECODED_LIMIT)
    args = parser.parse_args()
    try:
        report = rebuild(args.source, args.destination, args.pins, args.expected_pins_sha256,
                         max_compressed_bytes=args.max_compressed_bytes,
                         max_decoded_bytes=args.max_decoded_bytes)
        print(json.dumps(report, indent=2))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    main()
