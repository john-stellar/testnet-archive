#!/usr/bin/env python3
"""Verify individual ledger records in a local Galexie batch."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import struct
import sys
from pathlib import Path

from stellar_sdk import xdr
from xdrlib3 import Unpacker

DEFAULT_LIMIT = 128 * 1024**2


def verify_records(data, first, last, *, on_record=None):
    """Reject incomplete, duplicated, malformed, or out-of-order records."""
    if not 2 <= first <= last <= 2**32 - 1:
        raise ValueError("invalid expected ledger bounds")
    if len(data) < 12:
        raise ValueError("malformed XDR batch header")
    start, end, count = struct.unpack_from(">III", data)
    if (start, end) != (first, last):
        raise ValueError("batch bounds do not match expected range")
    expected = last - first + 1
    if count != expected:
        raise ValueError(f"missing or extra ledger records: expected {expected}, declared {count}")
    unpacker = Unpacker(data)
    unpacker.set_position(12)
    seen = set()
    out_of_order = False
    for index in range(count):
        offset = unpacker.get_position()
        if offset == len(data):
            raise ValueError(f"missing ledger record at batch position {index + 1}")
        try:
            record = xdr.LedgerCloseMeta.unpack(unpacker)
            arm = {0: record.v0, 1: record.v1, 2: record.v2}.get(record.v)
            if arm is None:
                raise ValueError("unsupported LedgerCloseMeta version")
            seq = arm.ledger_header.header.ledger_seq.uint32
            if record.to_xdr_bytes() != data[offset:unpacker.get_position()]:
                raise ValueError("noncanonical XDR encoding")
        except Exception as exc:
            # Generated XDR decoders can raise EOFError, ValueError, and other
            # decoding exceptions; never attempt to resynchronize after one.
            raise ValueError(f"malformed ledger record {index + 1} at byte {offset}: {exc}") from exc
        if seq in seen:
            raise ValueError(f"duplicated ledger record: {seq}")
        if not first <= seq <= last:
            raise ValueError(f"ledger {seq} outside expected range {first}-{last}")
        if on_record is not None:
            on_record(record)
        seen.add(seq)
        out_of_order |= seq != first + index
    if unpacker.get_position() != len(data):
        raise ValueError("malformed batch: trailing bytes or extra ledger records")
    if out_of_order:
        raise ValueError("ledger records are out of sequence")
    return count


def verify_batch(path, first, last, max_decoded_bytes=DEFAULT_LIMIT):
    """Decode exactly one bounded Zstandard frame, then verify its records."""
    # Use the same bounded streaming decoder and temporary-file lifecycle as
    # collection audits and database ingestion. Import lazily because the
    # archive verifier calls verify_records after mapping the decoded file.
    from testnet_archive import verify_sequences

    verify_sequences(Path(path), first, last, max_decoded_bytes)
    return last - first + 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("first", type=int, help="Expected first ledger from the object key")
    parser.add_argument("last", type=int, help="Expected last ledger from the object key")
    parser.add_argument("--max-decoded-bytes", type=int, default=DEFAULT_LIMIT)
    args = parser.parse_args()
    try:
        count = verify_batch(args.artifact, args.first, args.last, args.max_decoded_bytes)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"error: {exc}\n")
    print(f"Verified {count} contiguous ledger records (XDR and sequence only).")


if __name__ == "__main__":
    sys.exit(main())
