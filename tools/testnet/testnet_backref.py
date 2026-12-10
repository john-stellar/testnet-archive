#!/usr/bin/env python3
"""Create and check local, hash-bound references to Stellar Testnet exports.

This checks byte integrity, NOT whether an export belongs to canonical consensus.
"""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import stat
from pathlib import Path

SCHEMA = "stellar-testnet-backref-v1"
PASSPHRASE = "Test SDF Network ; September 2015"
NETWORK_ID = hashlib.sha256(PASSPHRASE.encode("utf-8")).hexdigest()
HEX_SHA256 = re.compile(r"[a-f0-9]{64}\Z")


SCOPE = "local byte integrity only; NOT consensus authenticity"
MAX_LEDGER = 2**32 - 1


def fingerprint(path):
    path = Path(path)
    if not path.is_file():
        raise ValueError("artifact must be a regular file")
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        before = os.fstat(source.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("artifact must be a regular file")
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
        after = os.fstat(source.fileno())
    def identity(info):
        return (info.st_dev, info.st_ino, info.st_size,
                info.st_mtime_ns, info.st_ctime_ns)
    if (size != before.st_size or identity(before) != identity(after)
            or identity(after) != identity(path.stat())):
        raise ValueError("artifact changed during hashing")
    return size, digest.hexdigest()


def file_digest(path):
    return fingerprint(path)[1]


def validate_bounds(first, last):
    if (type(first) is not int or type(last) is not int
            or not 2 <= first <= last <= MAX_LEDGER):
        raise ValueError("invalid ledger range")


def validate_digest(value):
    if not isinstance(value, str) or not HEX_SHA256.fullmatch(value.lower()):
        raise ValueError("invalid SHA-256")
    return value.lower()


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def validate_reset_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("reset date must be YYYY-MM-DD")
    dt.date.fromisoformat(value)
    return value


def make_manifest(artifact, reset_date, source_uri, first_ledger, last_ledger):
    validate_reset_date(reset_date)
    validate_bounds(first_ledger, last_ledger)
    if not isinstance(source_uri, str) or not source_uri.strip():
        raise ValueError("source URI is required")
    path = Path(artifact)
    size, digest = fingerprint(path)
    return {
        "schema": SCHEMA,
        "network_passphrase": PASSPHRASE,
        "network_id": NETWORK_ID,
        "reset_date": reset_date,
        "ledger_range": {"first": first_ledger, "last": last_ledger},
        "source_uri": source_uri,
        "artifact_name": path.name,
        "artifact_size_bytes": size,
        "artifact_sha256": digest,
        "captured_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "verification_scope": SCOPE,
    }


def verify(artifact, manifest_path, expected_sha256=None, expected_manifest_sha256=None):
    return verify_with_manifest_digest(artifact, manifest_path, expected_sha256,
                                       expected_manifest_sha256)[0]


def verify_with_manifest_digest(artifact, manifest_path, expected_sha256=None,
                                expected_manifest_sha256=None):
    """Return verified metadata and the digest of the exact bytes parsed."""
    raw = Path(manifest_path).read_bytes()
    manifest_digest = hashlib.sha256(raw).hexdigest()
    if expected_manifest_sha256 is not None:
        if manifest_digest != validate_digest(expected_manifest_sha256):
            raise ValueError("manifest does not match independent manifest SHA-256")
    manifest = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
    if not isinstance(manifest, dict) or manifest.get("schema") != SCHEMA:
        raise ValueError("unsupported manifest schema")
    if manifest.get("network_passphrase") != PASSPHRASE or manifest.get("network_id") != NETWORK_ID:
        raise ValueError("manifest network identity mismatch")
    if manifest.get("verification_scope") != SCOPE:
        raise ValueError("unsupported verification scope")
    validate_reset_date(manifest.get("reset_date"))
    bounds = manifest.get("ledger_range")
    if not isinstance(bounds, dict):
        raise ValueError("invalid ledger range")
    validate_bounds(bounds.get("first"), bounds.get("last"))
    if not isinstance(manifest.get("source_uri"), str) or not manifest["source_uri"].strip():
        raise ValueError("missing source URI")
    if not isinstance(manifest.get("artifact_name"), str) or not manifest["artifact_name"].strip():
        raise ValueError("missing artifact name")
    timestamp = manifest.get("captured_at_utc")
    if not isinstance(timestamp, str):
        raise ValueError("missing capture timestamp")
    captured = dt.datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    if captured.utcoffset() != dt.timedelta(0):
        raise ValueError("capture timestamp must be UTC")
    recorded = manifest.get("artifact_sha256")
    if not isinstance(recorded, str) or not HEX_SHA256.fullmatch(recorded):
        raise ValueError("invalid recorded digest")
    if expected_sha256 is not None and recorded != validate_digest(expected_sha256):
        raise ValueError("manifest does not match independent expected SHA-256")
    recorded_size = manifest.get("artifact_size_bytes")
    if type(recorded_size) is not int or recorded_size < 0:
        raise ValueError("invalid artifact size")
    size, digest = fingerprint(artifact)
    if size != recorded_size:
        raise ValueError("artifact size differs from manifest")
    if digest != recorded:
        raise ValueError("artifact digest differs from manifest")
    return manifest, manifest_digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    capture = sub.add_parser("capture", help="Record a locally saved export's digest")
    capture.add_argument("artifact", type=Path)
    capture.add_argument("--reset-date", required=True)
    capture.add_argument("--source-uri", required=True)
    capture.add_argument("--first-ledger", type=int, required=True)
    capture.add_argument("--last-ledger", type=int, required=True)
    capture.add_argument("--out", type=Path, required=True)
    check = sub.add_parser("verify", help="Verify local bytes against a saved manifest")
    check.add_argument("artifact", type=Path)
    check.add_argument("--manifest", type=Path, required=True)
    check.add_argument("--expected-sha256", help="SHA-256 pinned separately from the manifest")
    check.add_argument("--expected-manifest-sha256", help="SHA-256 of the exact manifest bytes pinned independently")
    args = parser.parse_args()
    try:
        if args.command == "capture":
            entry = make_manifest(args.artifact, args.reset_date, args.source_uri,
                                  args.first_ledger, args.last_ledger)
            # Prevent accidental overwrites of a prior record.
            raw = (json.dumps(entry, indent=2, sort_keys=True) + "\n").encode("utf-8")
            with args.out.open("xb") as destination:
                destination.write(raw)
            print(f"Recorded SHA-256: {entry['artifact_sha256']}")
            print(f"Manifest SHA-256: {hashlib.sha256(raw).hexdigest()}")
        else:
            entry = verify(args.artifact, args.manifest, args.expected_sha256,
                           args.expected_manifest_sha256)
            print(f"Byte integrity OK: {entry['artifact_sha256']}")
            if args.expected_manifest_sha256 is None:
                print("Manifest metadata is not independently pinned.")
            print("This does not establish consensus authenticity.")
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    main()
