"""Extract canonical ledger headers from decoded and retained close metadata."""

from dataclasses import dataclass

from stellar_sdk import xdr

from ledger_header_hash import validate_header_hash


@dataclass(frozen=True)
class LedgerHeader:
    ledger_sequence: int
    ledger_hash: bytes
    previous_ledger_hash: bytes
    close_time: int
    ledger_version: int
    header_xdr: bytes


def extract_ledger_header(record):
    """Project the header schema fields from one supported LedgerCloseMeta."""
    if record.v not in (0, 1, 2):
        raise ValueError("Unsupported LedgerCloseMeta version")
    arm = getattr(record, f"v{record.v}")
    if arm is None:
        raise ValueError("Missing LedgerCloseMeta arm")
    entry = arm.ledger_header
    header = entry.header
    verified = validate_header_hash(entry)
    sequence = verified["ledger_sequence"]
    if sequence == 0:
        raise ValueError("Invalid ledger header sequence")
    return LedgerHeader(
        ledger_sequence=sequence,
        ledger_hash=bytes.fromhex(verified["ledger_hash"]),
        previous_ledger_hash=header.previous_ledger_hash.hash,
        close_time=int.from_bytes(header.scp_value.close_time.to_xdr_bytes(), "big"),
        ledger_version=header.ledger_version.uint32,
        header_xdr=header.to_xdr_bytes(),
    )


def read_ledger_header(connection, reset_date, ledger_sequence):
    """Extract a verified header from a reset-qualified retained ledger.

    Return None if the ledger is absent; reject corrupted or mismatched data.
    """
    row = connection.execute(
        "SELECT close_meta, protocol_version FROM ingested_ledgers "
        "WHERE reset_date = %s AND sequence = %s",
        (reset_date, ledger_sequence)).fetchone()
    if row is None:
        return None
    payload = bytes(row[0])
    try:
        record = xdr.LedgerCloseMeta.from_xdr_bytes(payload)
        if record.to_xdr_bytes() != payload:
            raise ValueError("Noncanonical stored ledger close metadata")
    except (ValueError, EOFError, OverflowError, TypeError, AssertionError) as exc:
        raise ValueError("Invalid stored ledger close metadata") from exc
    header = extract_ledger_header(record)
    if header.ledger_sequence != ledger_sequence:
        raise ValueError("Stored ledger sequence does not match requested ledger")
    if header.ledger_version != row[1]:
        raise ValueError("Stored protocol version does not match ledger header")
    return header
