"""Verify the SHA-256 hash of an individual Stellar LedgerHeader."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import hashlib
import json
from pathlib import Path


def validate_header_hash(entry):
    """Verify a decoded LedgerHeaderHistoryEntry; return its sequence and hash."""
    header = entry.header
    sequence = header.ledger_seq.uint32
    expected = entry.hash.hash
    actual = hashlib.sha256(header.to_xdr_bytes()).digest()
    if actual != expected:
        raise ValueError(f"ledger {sequence}: header hash mismatch: "
                         f"expected {expected.hex()}, calculated {actual.hex()}")
    return {"ledger_sequence": sequence, "ledger_hash": actual.hex()}


def validate_ledger_hash(meta):
    """Verify the header of a decoded LedgerCloseMeta (v0, v1, or v2)."""
    if meta.v not in (0, 1, 2):
        raise ValueError(f"unsupported LedgerCloseMeta version: {meta.v}")
    arm = getattr(meta, f"v{meta.v}")
    if arm is None:
        raise ValueError(f"missing LedgerCloseMeta v{meta.v} arm")
    return validate_header_hash(arm.ledger_header)


def verify_xdr(raw, *, metadata=False):
    """Check one binary XDR entry or record, rejecting noncanonical encodings."""
    from stellar_sdk import xdr

    decoder = xdr.LedgerCloseMeta if metadata else xdr.LedgerHeaderHistoryEntry
    try:
        decoded = decoder.from_xdr_bytes(raw)
        if decoded.to_xdr_bytes() != raw:
            raise ValueError("noncanonical or trailing XDR data")
    except (ValueError, EOFError, OverflowError, TypeError, AssertionError) as exc:
        raise ValueError("invalid individual ledger XDR") from exc
    return validate_ledger_hash(decoded) if metadata else validate_header_hash(decoded)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path, help="Binary LedgerHeaderHistoryEntry XDR")
    parser.add_argument("--metadata", action="store_true", help="Read LedgerCloseMeta instead")
    parser.add_argument("--max-bytes", type=int, default=128 * 1024**2)
    args = parser.parse_args()
    try:
        if args.max_bytes <= 0:
            raise ValueError("byte limit must be positive")
        with args.record.open("rb") as source:
            raw = source.read(args.max_bytes + 1)
        if not raw or len(raw) > args.max_bytes:
            raise ValueError("record is empty or exceeds byte limit")
        print(json.dumps(verify_xdr(raw, metadata=args.metadata)))
    except (OSError, ValueError, ImportError) as exc:
        parser.exit(1, f"error: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
