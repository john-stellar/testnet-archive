#!/usr/bin/env python3
"""Build or independently recheck a deterministic, offline historical evidence ZIP."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[1]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

import testnet_backref as backref
from testnet_archive import DEFAULT_DECODED_LIMIT, verify_sequences
from verification_provenance import (BYTE_SEQUENCE, verification_provenance,
                                     validate_recorded_provenance)

LEGACY_SCHEMA = "stellar-testnet-evidence-v1"
SCHEMA = "stellar-testnet-evidence-v2"
ARTIFACT = "artifact.xdr.zst"
MANIFEST = "manifest.backref.json"
REPORT = "verification.json"
MEMBERS = (ARTIFACT, MANIFEST, REPORT)
MAX_ARTIFACT = 1024**3
MAX_METADATA = 256 * 1024


def copy_bounded(source, destination, limit):
    total = 0
    with destination.open("xb") as target:
        while True:
            chunk = source.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise ValueError("evidence member exceeds size limit")
            target.write(chunk)


def report_bytes(folder, max_decoded_bytes, *, legacy=False, recorded_provenance=None):
    artifact, manifest = folder / ARTIFACT, folder / MANIFEST
    metadata = backref.verify(artifact, manifest)
    bounds = metadata["ledger_range"]
    verify_sequences(artifact, bounds["first"], bounds["last"], max_decoded_bytes)
    report = {
        "schema": LEGACY_SCHEMA if legacy else SCHEMA,
        "network_id": metadata["network_id"],
        "reset_date": metadata["reset_date"],
        "ledger_range": bounds,
        "source_uri": metadata["source_uri"],
        "artifact_name": metadata["artifact_name"],
        "artifact_size_bytes": metadata["artifact_size_bytes"],
        "artifact_sha256": metadata["artifact_sha256"],
        "manifest_sha256": backref.file_digest(manifest),
        "status": "byte-and-sequence-match",
        "scope": "Local byte integrity and XDR ledger sequence only; not source or consensus authenticity.",
    }
    if not legacy:
        report["verification_provenance"] = (
            verification_provenance(BYTE_SEQUENCE) if recorded_provenance is None
            else validate_recorded_provenance(recorded_provenance, BYTE_SEQUENCE))
    return (json.dumps(report, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("utf-8")


def write_member(package, folder, name):
    # No host timestamps, permissions, path names, or compression variability.
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    info.compress_type = zipfile.ZIP_STORED
    info.file_size = (folder / name).stat().st_size
    with (folder / name).open("rb") as source, package.open(info, "w") as target:
        shutil.copyfileobj(source, target, 1024 * 1024)


def create_package(artifact, manifest, output, *, max_artifact_bytes=MAX_ARTIFACT,
                   max_decoded_bytes=DEFAULT_DECODED_LIMIT):
    output = Path(output)
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    # Stage only the two explicitly selected files, never a directory or glob.
    # Build and validate the exact staged bytes before publishing atomically.
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        folder = Path(temporary)
        for path, name, limit in ((artifact, ARTIFACT, max_artifact_bytes),
                                  (manifest, MANIFEST, MAX_METADATA)):
            path = Path(path)
            if not path.is_file() or path.is_symlink():
                raise ValueError("evidence input must be a regular, non-symlink file")
            with path.open("rb") as source:
                copy_bounded(source, folder / name, limit)
        report = report_bytes(folder, max_decoded_bytes)
        if len(report) > MAX_METADATA:
            raise ValueError("verification report exceeds size limit")
        (folder / REPORT).write_bytes(report)
        staged = folder / "package.zip"
        with zipfile.ZipFile(staged, "w") as package:
            for name in MEMBERS:
                write_member(package, folder, name)
        digest = backref.file_digest(staged)
        # A hard link fails rather than replacing an existing destination.
        os.link(staged, output)
    return digest


def verify_package(path, *, expected_sha256=None, max_artifact_bytes=MAX_ARTIFACT,
                   max_decoded_bytes=DEFAULT_DECODED_LIMIT):
    path = Path(path)
    digest = backref.file_digest(path)
    if expected_sha256 is not None and digest != backref.validate_digest(expected_sha256):
        raise ValueError("package does not match independent SHA-256")
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        with zipfile.ZipFile(path) as package:
            if package.namelist() != list(MEMBERS):
                raise ValueError("unexpected or duplicate evidence members")
            for member in package.infolist():
                limit = max_artifact_bytes if member.filename == ARTIFACT else MAX_METADATA
                if member.compress_type != zipfile.ZIP_STORED or member.file_size > limit:
                    raise ValueError("unsupported evidence member compression or size")
                # Do not extract arbitrary paths; the exact names were checked above.
                with package.open(member) as source:
                    copy_bounded(source, folder / member.filename, limit)
        saved = (folder / REPORT).read_bytes()
        try:
            recorded = json.loads(saved, object_pairs_hook=backref.unique_keys)
        except (UnicodeError, ValueError) as exc:
            raise ValueError("verification report differs from reproduced report") from exc
        if not isinstance(recorded, dict) or recorded.get("schema") not in (LEGACY_SCHEMA, SCHEMA):
            raise ValueError("verification report differs from reproduced report")
        legacy = recorded["schema"] == LEGACY_SCHEMA
        provenance = None if legacy else validate_recorded_provenance(
            recorded.get("verification_provenance"), BYTE_SEQUENCE)
        # Recompute all evidence claims. Historical version strings are recorded
        # metadata, not independently reproducible facts about the creator.
        report = report_bytes(folder, max_decoded_bytes, legacy=legacy,
                              recorded_provenance=provenance)
        if saved != report:
            raise ValueError("verification report differs from reproduced report")
    if backref.file_digest(path) != digest:
        raise ValueError("package changed during verification")
    return {"package_sha256": digest, "independent_package_pin_matched": expected_sha256 is not None,
            "verification": json.loads(report),
            "replay_verification_provenance": verification_provenance(BYTE_SEQUENCE)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create")
    create.add_argument("artifact", type=Path)
    create.add_argument("manifest", type=Path)
    create.add_argument("output", type=Path)
    verify = commands.add_parser("verify")
    verify.add_argument("package", type=Path)
    verify.add_argument("--expected-sha256", help="Package digest obtained independently")
    for command in (create, verify):
        command.add_argument("--max-artifact-bytes", type=int, default=MAX_ARTIFACT)
        command.add_argument("--max-decoded-bytes", type=int, default=DEFAULT_DECODED_LIMIT)
    args = parser.parse_args()
    limits = dict(max_artifact_bytes=args.max_artifact_bytes,
                  max_decoded_bytes=args.max_decoded_bytes)
    try:
        if args.command == "create":
            digest = create_package(args.artifact, args.manifest, args.output, **limits)
            result = {"package_sha256": digest}
        else:
            result = verify_package(args.package, expected_sha256=args.expected_sha256, **limits)
    except (OSError, ValueError, TypeError, KeyError, zipfile.BadZipFile, RuntimeError) as exc:
        parser.exit(1, f"error: {exc}\n")
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
