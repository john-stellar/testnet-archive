#!/usr/bin/env python3
"""Discover, collect, and audit reset-specific public Stellar Testnet backups."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
from email.utils import parsedate_to_datetime
import hashlib
import http.client
import json
import mmap
import os
import random
import re
import shutil
import ssl
import struct
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import testnet_backref as backref
from job_metrics import record_received
from datalake_discovery import (
    BUCKET, PREFIX, NS, MAX_LIST_BYTES, RETRY_CODES, REQUEST_TIMEOUT,
    MAX_RETRY_DELAY, KEY_PATTERN, LISTED_METADATA, NoRedirect, InterruptedDownload,
    request, retry_after_seconds, retry, object_key, listed_metadata, list_page,
    all_entries, list_resets, batch_overlaps, inventory, coverage,
)

MAX_MANIFEST_BYTES = 256 * 1024
DEFAULT_DECODED_LIMIT = 4 * 1024**3
ZSTD_MAGIC = bytes.fromhex("28b52ffd")


def backup_path(reset, relative):
    """Stable archive-relative directory for a validated source object."""
    object_key(reset, relative)
    key = Path(relative)
    return Path(reset) / key.parent / (key.name + ".backup")


def validate_backup_location(root, path, record):
    """Bind collected manifests to the exact reset and source key on disk."""
    source = record.get("source_uri")
    prefix = "s3://aws-public-blockchain/" + PREFIX
    relative_path = path.relative_to(root)
    # Preserve support for loose, manually captured manifests from other sources.
    if not ("ingestion" in record or
            any(part.endswith(".backup") for part in relative_path.parts[:-1]) or
            (isinstance(source, str) and source.startswith(prefix))):
        return
    reset = backref.validate_reset_date(record.get("reset_date"))
    source_prefix = prefix + reset + "/"
    if not isinstance(source, str) or not source.startswith(source_prefix):
        raise ValueError("backup source does not match reset storage path")
    relative = source[len(source_prefix):]
    _, first, last = object_key(reset, relative)
    name = Path(relative).name
    expected = backup_path(reset, relative) / (name + ".backref.json")
    if (relative_path != expected or record.get("artifact_name") != name or
            record.get("ledger_range") != {"first": first, "last": last}):
        raise ValueError("backup does not match reset storage path or source key")
    current = root
    for part in expected.parts[:-1]:
        current = current / part
        if current.is_symlink():
            raise ValueError("symlink in reset storage path")


def response_length(response, limit):
    status = getattr(response, "status", 200)
    if status != 200 or response.headers.get("Content-Range"):
        raise ValueError("expected a complete HTTP 200 response")
    encoding = response.headers.get("Content-Encoding", "identity")
    if encoding.lower() != "identity":
        raise ValueError("unexpected HTTP content encoding")
    length = response.headers.get("Content-Length")
    if length is None or not re.fullmatch(r"[0-9]{1,20}", length):
        raise ValueError("missing or invalid Content-Length")
    length = int(length)
    if not 0 < length <= limit:
        raise ValueError("object exceeds download limit or is empty")
    return length


def safe_directory(root, parts):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    root = root.resolve(strict=True)
    current = root
    for part in parts:
        current = current / part
        current.mkdir(exist_ok=True)
        if current.is_symlink() or not current.is_dir():
            raise ValueError("unsafe archive directory")
    return current


def sync_file(destination):
    destination.flush()
    os.fsync(destination.fileno())


def sync_directory(path):
    # Directory fsync is available on POSIX, not generally on Windows.
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def validate_payload(path, first, last, max_decoded_bytes, *, decoded_sink=None):
    """Validate one complete Zstd frame and the three XDR batch header fields.

    This deliberately does not parse individual LedgerCloseMeta values.
    """
    try:
        import zstandard
    except ImportError as exc:
        raise ValueError("install ingestion dependencies: python -m pip install -r requirements.txt") from exc
    if type(max_decoded_bytes) is not int or max_decoded_bytes < 12:
        raise ValueError("decoded byte limit must be at least 12")
    header = bytearray()
    total = 0
    try:
        # Galexie can advertise an 8 MiB window even for a small ledger.
        decoder = zstandard.ZstdDecompressor(max_window_size=8 * 1024**2).decompressobj()
        with path.open("rb") as source:
            if source.read(4) != ZSTD_MAGIC:
                raise ValueError("invalid Zstandard frame magic")
            source.seek(0)
            # Small input chunks bound temporary decoded allocations for RLE blocks.
            for chunk in iter(lambda: source.read(1024), b""):
                if decoder.eof:
                    raise ValueError("unexpected trailing compressed data")
                decoded = decoder.decompress(chunk)
                total += len(decoded)
                if total > max_decoded_bytes:
                    raise ValueError("decoded data exceeds limit")
                header.extend(decoded[:max(0, 12 - len(header))])
                if decoded_sink is not None:
                    decoded_sink.write(decoded)
                if decoder.unused_data:
                    raise ValueError("unexpected trailing compressed data")
        if not decoder.eof:
            raise ValueError("truncated Zstandard frame")
    except zstandard.ZstdError as exc:
        raise ValueError("invalid Zstandard frame") from exc
    if len(header) != 12:
        raise ValueError("truncated XDR batch header")
    if struct.unpack(">III", header) != (first, last, last - first + 1):
        raise ValueError("XDR batch header does not match object key")
    # Each declared element has at least a four-byte discriminant.
    if total < 12 + 4 * (last - first + 1) or total % 4:
        raise ValueError("implausible XDR batch size")
    return total


def verify_sequences(path, first, last, max_decoded_bytes=DEFAULT_DECODED_LIMIT, *, on_record=None):
    """Decode every ledger in a bounded batch and enforce its exact inclusive range."""
    backref.validate_bounds(first, last)
    try:
        from verify_ledger_records import verify_records
    except ImportError as exc:
        raise ValueError("install verification dependencies: python -m pip install -r requirements.txt") from exc

    # Keep the decoded batch on disk rather than accumulating it in Python memory.
    # Reuse the standalone verifier so both paths enforce the same XDR rules.
    with tempfile.TemporaryFile() as decoded:
        total = validate_payload(path, first, last, max_decoded_bytes, decoded_sink=decoded)
        decoded.flush()
        with mmap.mmap(decoded.fileno(), 0, access=mmap.ACCESS_READ) as data:
            verify_records(data, first, last, on_record=on_record)
    return total


def verified_existing(root, folder, reset, relative, max_decoded_bytes):
    """Validate the canonical object before comparing it with a new observation."""
    name = Path(relative).name
    artifact, manifest = folder / name, folder / (name + ".backref.json")
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("unsafe existing backup directory")
    if any(path.is_symlink() or not path.is_file() for path in (artifact, manifest)):
        raise ValueError("existing backup is incomplete or unsafe")
    if manifest.stat().st_size > MAX_MANIFEST_BYTES:
        raise ValueError("existing manifest exceeds size limit")
    record = backref.verify(artifact, manifest)
    validate_backup_location(root, manifest, record)
    _, first, last = object_key(reset, relative)
    validate_payload(artifact, first, last, max_decoded_bytes)
    return record


class ConflictingObject(ValueError):
    """A complete upstream observation disagrees with the immutable backup."""


def quarantine_conflict(parent, stage, artifact, name, key, existing, digest, source):
    # Do not use the canonical artifact/manifest suffixes: archive discovery,
    # replication, and publication must not mistake evidence for a backup.
    target = parent / ("." + name + ".conflict-" + digest)
    size = artifact.stat().st_size
    evidence = {
        "schema": "stellar-testnet-object-conflict-v1",
        "source_uri": "s3://aws-public-blockchain/" + key,
        "existing_sha256": existing["artifact_sha256"],
        "observed_sha256": digest,
        "observed_size_bytes": size,
        "source_headers": source,
    }
    if os.path.lexists(target):
        payload, metadata = target / "artifact.bin", target / "conflict.json"
        if (target.is_symlink() or not target.is_dir()
                or any(p.is_symlink() or not p.is_file() for p in (payload, metadata))
                or metadata.stat().st_size > MAX_MANIFEST_BYTES):
            raise ValueError("unsafe existing quarantine evidence")
        previous = json.loads(metadata.read_text(encoding="utf-8"),
                              object_pairs_hook=backref.unique_keys)
        if (not isinstance(previous, dict)
                or any(previous.get(k) != v for k, v in evidence.items() if k != "source_headers")
                or backref.fingerprint(payload) != (size, digest)):
            raise ValueError("existing quarantine evidence does not match conflict")
    else:
        artifact.rename(stage / "artifact.bin")
        raw = (json.dumps(evidence, indent=2, sort_keys=True) + "\n").encode("utf-8")
        if len(raw) > MAX_MANIFEST_BYTES:
            raise ValueError("conflict metadata exceeds size limit")
        with (stage / "conflict.json").open("xb") as destination:
            destination.write(raw)
            sync_file(destination)
        sync_directory(stage)
        stage.rename(target)
        sync_directory(parent)
    return target


def collect(reset, relative, root, max_bytes, opener=request, *, attempts=3,
            max_decoded_bytes=DEFAULT_DECODED_LIMIT, expected_sha256=None, sleep=time.sleep,
            recheck_existing=False, expected_size=None, reuse_existing=False):
    key, first, last = object_key(reset, relative)
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError("download limit must be positive")
    if expected_sha256 is not None:
        expected_sha256 = backref.validate_digest(expected_sha256)
    location = backup_path(reset, relative)
    parent = safe_directory(root, location.parent.parts)
    root = Path(root).resolve(strict=True)
    name = Path(relative).name
    folder = parent / location.name
    # A recovered attempt may have published the immutable folder before its
    # queue checkpoint (or even before releasing the collector reservation).
    # Validate without touching that reservation or contacting upstream.
    if reuse_existing and os.path.lexists(folder):
        existing = verified_existing(root, folder, reset, relative, max_decoded_bytes)
        size = existing["artifact_size_bytes"]
        digest = existing["artifact_sha256"]
        if not 0 < size <= max_bytes or (expected_size is not None and size != expected_size):
            raise ValueError("existing backup size differs from listing or limit")
        if expected_sha256 is not None and digest != expected_sha256:
            raise ValueError("existing backup does not match independent SHA-256")
        sync_directory(folder)
        sync_directory(parent)
        return {"reused": True, "artifact_sha256": digest}
    lock = parent / ("." + name + ".lock")
    lock.mkdir()  # Exclusive reservation across cooperating collectors.
    stage = None
    try:
        existing = None
        if os.path.lexists(folder):
            if not recheck_existing:
                raise FileExistsError(f"backup already exists: {folder}")
            existing = verified_existing(root, folder, reset, relative, max_decoded_bytes)
        stage = Path(tempfile.mkdtemp(prefix="." + name + ".partial-", dir=parent))
        artifact = stage / name
        url = BUCKET + "/" + urllib.parse.quote(key, safe="/")

        def download():
            digest = hashlib.sha256()
            with opener(url) as response, artifact.open("wb") as destination:
                headers = response.headers
                length = response_length(response, max_bytes)
                if existing is None and expected_size is not None and length != expected_size:
                    raise ValueError("response size differs from listing")
                for field, expected in (("start-ledger", str(first)), ("end-ledger", str(last)),
                                        ("network-passphrase", backref.PASSPHRASE),
                                        ("compression-type", "zstd")):
                    actual = headers.get("x-amz-meta-" + field)
                    if actual is not None:
                        matches = (actual.lower() in ("zst", "zstd", "zstandard")
                                   if field == "compression-type" else actual == expected)
                        if not matches:
                            raise ValueError("source metadata mismatch: " + field + ": " + repr(actual))
                total = 0
                for chunk in iter(lambda: response.read(1024 * 1024), b""):
                    record_received(len(chunk))
                    total += len(chunk)
                    if total > length or total > max_bytes:
                        raise ValueError("object exceeds declared length or download limit")
                    digest.update(chunk)
                    destination.write(chunk)
                if total != length:
                    raise InterruptedDownload("incomplete download")
                sync_file(destination)
                source = {field: headers[field] for field in ("ETag", "Last-Modified", "x-amz-version-id", "x-amz-meta-compression-type")
                          if headers.get(field) is not None}
            return digest.hexdigest(), source

        received_digest, source = retry(download, attempts, sleep)
        if existing is not None and received_digest != existing["artifact_sha256"]:
            target = quarantine_conflict(parent, stage, artifact, name, key, existing,
                                         received_digest, source)
            if not stage.exists():
                stage = None
            raise ConflictingObject(f"upstream object conflicts with backup; quarantined at {target}")
        if expected_size is not None and artifact.stat().st_size != expected_size:
            raise ValueError("response size differs from listing")
        if expected_sha256 is not None and received_digest != expected_sha256:
            raise ValueError("download does not match independent SHA-256")
        if existing is not None:
            return {"reused": True, "artifact_sha256": received_digest}
        decoded_size = validate_payload(artifact, first, last, max_decoded_bytes)
        manifest = backref.make_manifest(artifact, reset, "s3://aws-public-blockchain/" + key, first, last)
        if manifest["artifact_sha256"] != received_digest:
            raise ValueError("download changed after streaming")
        manifest["ingestion"] = {"source_headers": source, "decoded_size_bytes": decoded_size,
                                 "validation": "complete Zstandard frame and XDR batch header only"}
        raw = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
        if len(raw) > MAX_MANIFEST_BYTES:
            raise ValueError("manifest exceeds size limit")
        manifest_name = name + ".backref.json"
        with (stage / manifest_name).open("xb") as destination:
            destination.write(raw)
            sync_file(destination)
        sync_directory(stage)
        if os.path.lexists(folder):
            raise FileExistsError(f"backup already exists: {folder}")
        stage.rename(folder)
        stage = None
        sync_directory(parent)
        return {"artifact": str(folder / name), "manifest": str(folder / manifest_name),
                "artifact_sha256": received_digest,
                "manifest_sha256": hashlib.sha256(raw).hexdigest(),
                "decoded_size_bytes": decoded_size,
                "scope": "Complete Zstandard frame and XDR batch header checked; individual ledgers and consensus not verified."}
    finally:
        if stage is not None and stage.exists():
            shutil.rmtree(stage)
        lock.rmdir()


def ledger_close_time(record):
    """Return the XDR header's SCP close time in Unix seconds."""
    arm = getattr(record, f"v{record.v}")
    value = int.from_bytes(arm.ledger_header.header.scp_value.close_time.to_xdr_bytes(), "big")
    if value > 253402300799:
        raise ValueError("ledger close time exceeds supported UTC date range")
    return value


def extend_timestamp_bounds(bounds, value):
    bounds[0] = value if bounds[0] is None else min(bounds[0], value)
    bounds[1] = value if bounds[1] is None else max(bounds[1], value)


def audit(root, *, verify_ledger_sequences=False, verify_hash_chain=False,
          max_decoded_bytes=DEFAULT_DECODED_LIMIT, include_timestamps=False):
    root = Path(root)
    if not root.is_dir():
        raise ValueError("archive directory does not exist")
    results = []
    by_reset = {}
    chains = {}
    timestamp_bounds = [None, None]
    if include_timestamps:
        verify_ledger_sequences = True
    if verify_hash_chain:
        from ledger_chain import BatchChain, compare_batches
    for path in sorted(root.rglob("*.backref.json")):
        if any(".partial-" in part for part in path.relative_to(root).parts[:-1]):
            continue
        row = {"manifest": str(path.relative_to(root)), "status": "failed"}
        try:
            if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
                raise ValueError("manifest is outside the archive")
            if not path.is_file() or path.stat().st_size > MAX_MANIFEST_BYTES:
                raise ValueError("manifest is not a regular file or exceeds size limit")
            record = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=backref.unique_keys)
            if not isinstance(record, dict):
                raise ValueError("manifest must be an object")
            validate_backup_location(root, path, record)
            name = record["artifact_name"]
            if (not isinstance(name, str) or name in ("", ".", "..")
                    or "/" in name or "\\" in name):
                raise ValueError("unsafe artifact filename")
            artifact = path.parent / name
            if artifact.is_symlink() or not artifact.resolve().is_relative_to(root.resolve()):
                raise ValueError("artifact is outside the archive")
            verified = backref.verify(artifact, path)
            reset = verified["reset_date"]
            bounds = verified["ledger_range"]
            if verify_ledger_sequences or verify_hash_chain:
                batch_times = [None, None]
                chain = BatchChain() if verify_hash_chain else None

                def inspect_ledger(record):
                    if chain is not None:
                        chain.add(record)
                    if include_timestamps:
                        extend_timestamp_bounds(batch_times, ledger_close_time(record))

                verify_sequences(artifact, bounds["first"], bounds["last"], max_decoded_bytes,
                                 on_record=inspect_ledger if include_timestamps or verify_hash_chain else None)
                if chain is not None:
                    chains.setdefault(reset, []).append(chain)
                if include_timestamps and batch_times[0] is not None:
                    for value in batch_times:
                        extend_timestamp_bounds(timestamp_bounds, value)
            if include_timestamps:
                row.update(first_close_time=batch_times[0], last_close_time=batch_times[1],
                           source_uri=verified["source_uri"], size_bytes=verified["artifact_size_bytes"])
            by_reset.setdefault(reset, []).append((bounds["first"], bounds["last"]))
            row.update(status=("header-chain-match" if verify_hash_chain else
                               "sequence-match" if verify_ledger_sequences else "byte-match"),
                       reset_date=reset, ledger_range=bounds,
                       artifact_sha256=verified["artifact_sha256"])
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            row["error"] = str(exc)
        results.append(row)
    for folder in sorted(root.rglob("*.backup")):
        if folder.is_dir() and not any(".partial-" in part for part in folder.relative_to(root).parts):
            expected = folder / (folder.name.removesuffix(".backup") + ".backref.json")
            if not expected.is_file():
                results.append({"manifest": str(expected.relative_to(root)), "status": "failed",
                                "error": "backup folder lacks its manifest"})
    scope = ("Byte and decoded sequence matches; consensus authenticity is not established."
             if verify_ledger_sequences else
             "Byte matches only; declared coverage is not independently pinned or decoded.")
    report = {"scope": scope,
              "results": results, "resets": {date: coverage(ranges) for date, ranges in sorted(by_reset.items())},
              "failed": sum(row["status"] == "failed" for row in results)}
    if include_timestamps:
        report["ledger_timestamps"] = {
            "schema": "stellar-testnet-archive-timestamps-v1",
            "earliest_close_time": timestamp_bounds[0],
            "latest_close_time": timestamp_bounds[1],
        }
    if verify_hash_chain:
        report["scope"] = ("Byte, sequence, header hash, and within-batch chain checks; "
                           "cross-batch links reported separately. Gaps are unverified, "
                           "and consensus authenticity is not established.")
        report["hash_continuity"] = {date: compare_batches(batches)
                                     for date, batches in sorted(chains.items())}
        report["failed"] += sum(link["status"] in ("mismatch", "overlap")
                                for links in report["hash_continuity"].values() for link in links)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("resets", "list"):
        cmd = sub.add_parser(name)
        if name == "list":
            cmd.add_argument("reset")
        cmd.add_argument("--limit", type=int, default=100)
        pagination = cmd.add_mutually_exclusive_group()
        pagination.add_argument("--token", help="Continuation token from previous page")
        if name == "resets":
            pagination.add_argument("--all", action="store_true",
                                    help="Follow every page and return all reset dates")
        cmd.add_argument("--attempts", type=int, default=3)
    scan = sub.add_parser("inventory", help="Inventory all batches and coverage by reset")
    scan.add_argument("reset", nargs="?", help="Restrict inventory to one reset date")
    scan.add_argument("--limit", type=int, default=1000, help="S3 page size (not total limit)")
    scan.add_argument("--attempts", type=int, default=3)
    fetch = sub.add_parser("fetch")
    fetch.add_argument("reset")
    fetch.add_argument("key")
    fetch.add_argument("--archive", type=Path, required=True)
    fetch.add_argument("--max-bytes", type=int, default=1024**3)
    fetch.add_argument("--max-decoded-bytes", type=int, default=DEFAULT_DECODED_LIMIT)
    fetch.add_argument("--attempts", type=int, default=3)
    fetch.add_argument("--expected-sha256", help="Independently pinned compressed object hash")
    check = sub.add_parser("audit")
    check.add_argument("archive", type=Path)
    check.add_argument("--verify-sequences", action="store_true", help="Decode every ledger and check its declared sequence")
    check.add_argument("--verify-hash-chain", action="store_true",
                       help="Verify header hashes and previous-ledger links within and across batches per reset")
    check.add_argument("--max-decoded-bytes", type=int, default=DEFAULT_DECODED_LIMIT)
    timestamps = sub.add_parser("timestamps", help="Generate public ledger close-time bounds")
    timestamps.add_argument("archive", type=Path)
    timestamps.add_argument("--max-decoded-bytes", type=int, default=DEFAULT_DECODED_LIMIT)
    args = parser.parse_args()
    try:
        if args.command == "resets" and args.all:
            report = list_resets(limit=args.limit, attempts=args.attempts)
        elif args.command in ("resets", "list"):
            report = list_page(getattr(args, "reset", None), args.token, args.limit, attempts=args.attempts)
        elif args.command == "inventory":
            report = inventory(args.reset, limit=args.limit, attempts=args.attempts)
        elif args.command == "fetch":
            report = collect(args.reset, args.key, args.archive, args.max_bytes,
                             attempts=args.attempts, max_decoded_bytes=args.max_decoded_bytes,
                             expected_sha256=args.expected_sha256)
        elif args.command == "timestamps":
            report = audit(args.archive, include_timestamps=True,
                           max_decoded_bytes=args.max_decoded_bytes)
            if report["failed"]:
                raise ValueError("archive audit failed; refusing to publish partial timestamp bounds")
            report = report["ledger_timestamps"]
        else:
            report = audit(args.archive, verify_ledger_sequences=args.verify_sequences,
                           verify_hash_chain=args.verify_hash_chain,
                           max_decoded_bytes=args.max_decoded_bytes)
        print(json.dumps(report, indent=2))
        return 1 if report.get("failed") else 0
    except (OSError, ValueError, TypeError, ET.ParseError, http.client.HTTPException) as exc:
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
