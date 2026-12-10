#!/usr/bin/env python3
"""Verify a historical Testnet ledger-header chain against an independent hash."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import json
import mmap
import sys
import tempfile
from pathlib import Path

from stellar_sdk import xdr
from xdrlib3 import Unpacker

import testnet_archive as archive
import testnet_backref as backref
from ledger_header_hash import validate_header_hash
from verification_provenance import CHECKPOINT, verification_provenance


def batch_headers(artifact, first, last, limit):
    """Yield verified headers, requiring the complete batch's canonical XDR."""
    with tempfile.TemporaryFile() as decoded:
        archive.validate_payload(artifact, first, last, limit, decoded_sink=decoded)
        decoded.flush()
        with mmap.mmap(decoded.fileno(), 0, access=mmap.ACCESS_READ) as data:
            unpacker = Unpacker(data)
            unpacker.set_position(12)
            for sequence in range(first, last + 1):
                offset = unpacker.get_position()
                try:
                    meta = xdr.LedgerCloseMeta.unpack(unpacker)
                    arm = {0: meta.v0, 1: meta.v1, 2: meta.v2}.get(meta.v)
                    if arm is None:
                        raise ValueError("unsupported LedgerCloseMeta version")
                    if meta.to_xdr_bytes() != data[offset:unpacker.get_position()]:
                        raise ValueError("noncanonical XDR")
                except Exception as exc:
                    raise ValueError(f"malformed ledger record {sequence}: {exc}") from exc
                entry = arm.ledger_header
                result = validate_header_hash(entry)
                if result["ledger_sequence"] != sequence:
                    raise ValueError(f"expected ledger {sequence}, got {result['ledger_sequence']}")
                yield sequence, result["ledger_hash"], entry.header.previous_ledger_hash.hash.hex()
            if unpacker.get_position() != len(data):
                raise ValueError("trailing XDR data")


def verify_checkpoint(manifests, reset, first, checkpoint, checkpoint_hash,
                      max_decoded_bytes=archive.DEFAULT_DECODED_LIMIT):
    """Authenticate only the requested contiguous header interval ending at the pin."""
    backref.validate_reset_date(reset)
    backref.validate_bounds(first, checkpoint)
    pin = backref.validate_digest(checkpoint_hash)
    next_sequence = first
    previous_hash = None
    last_batch_end = None

    for manifest in manifests:
        manifest = Path(manifest)
        if next_sequence > checkpoint:
            raise ValueError("unexpected batch after checkpoint")
        if (not manifest.name.endswith(".backref.json") or manifest.is_symlink()
                or not manifest.is_file() or manifest.stat().st_size > archive.MAX_MANIFEST_BYTES):
            raise ValueError("invalid backup manifest")
        artifact = manifest.with_name(manifest.name.removesuffix(".backref.json"))
        if artifact.is_symlink() or not artifact.is_file():
            raise ValueError("invalid backup artifact")
        record = backref.verify(artifact, manifest)
        if record["reset_date"] != reset:
            raise ValueError("manifest reset does not match checkpoint reset")
        if record["artifact_name"] != artifact.name:
            raise ValueError("manifest artifact name mismatch")
        bounds = record["ledger_range"]
        start, end = bounds["first"], bounds["last"]
        if last_batch_end is None:
            if not start <= first <= end:
                raise ValueError("first batch does not contain requested first ledger")
        elif start != last_batch_end + 1:
            raise ValueError("gap, overlap, or out-of-order batch")

        # Exhaust the entire batch even if the checkpoint lies inside it.
        # Only headers within the requested interval are claimed as anchored.
        for sequence, digest, parent in batch_headers(artifact, start, end, max_decoded_bytes):
            if sequence < first or sequence > checkpoint:
                continue
            if sequence != next_sequence:
                raise ValueError(f"missing or unexpected ledger {sequence}")
            if previous_hash is not None and parent != previous_hash:
                raise ValueError(f"ledger {sequence}: previous ledger hash mismatch")
            previous_hash = digest
            next_sequence += 1
        last_batch_end = end

    if next_sequence != checkpoint + 1:
        raise ValueError("missing ledgers through checkpoint")
    if previous_hash != pin:
        raise ValueError("checkpoint hash mismatch")
    return {
        "reset_date": reset,
        "network_id": backref.NETWORK_ID,
        "first_ledger": first,
        "checkpoint_ledger": checkpoint,
        "checkpoint_hash": pin,
        "verified_header_count": checkpoint - first + 1,
        "verification_provenance": verification_provenance(CHECKPOINT),
        "scope": "Ledger headers linked to supplied checkpoint; trust in the pin is external. "
                 "Transaction contents, execution metadata, and SCP signatures are not verified.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reset-date", required=True)
    parser.add_argument("--first-ledger", required=True, type=int)
    parser.add_argument("--checkpoint-ledger", required=True, type=int)
    parser.add_argument("--checkpoint-hash", required=True, help="Independently trusted ledger-header SHA-256")
    parser.add_argument("--max-decoded-bytes", type=int, default=archive.DEFAULT_DECODED_LIMIT)
    parser.add_argument("manifests", nargs="+", type=Path, help="Backup manifests in ascending ledger order")
    args = parser.parse_args()
    try:
        report = verify_checkpoint(args.manifests, args.reset_date, args.first_ledger,
                                   args.checkpoint_ledger, args.checkpoint_hash, args.max_decoded_bytes)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"error: {exc}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
