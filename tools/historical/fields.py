"""Explicit field availability for reset-qualified historical ledger projections."""

from dataclasses import dataclass
from enum import Enum
from typing import Generic, TypeVar

from stellar_sdk import xdr

T = TypeVar("T")


class FieldState(str, Enum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    UNSUPPORTED = "unsupported"
    NOT_APPLICABLE = "not_applicable"


@dataclass(frozen=True)
class HistoricalField(Generic[T]):
    state: FieldState
    value: T | None = None

    def __post_init__(self):
        if not isinstance(self.state, FieldState):
            raise ValueError("Invalid historical field state")
        if (self.state is FieldState.AVAILABLE) != (self.value is not None):
            raise ValueError("Only available fields must carry a value")


def eviction_keys(record):
    """Return the recorded eviction-key vector, not inferred evictions.

    LedgerCloseMeta v0 has no such vector. For v1 and v2 the pinned SDK
    exposes the vector as evicted_keys, including a valid empty vector.
    """
    if record is None:
        return HistoricalField(FieldState.UNAVAILABLE)
    if record.v == 0:
        return HistoricalField(FieldState.UNSUPPORTED)
    if record.v not in (1, 2):
        return HistoricalField(FieldState.UNSUPPORTED)
    arm = getattr(record, f"v{record.v}")
    return HistoricalField(FieldState.AVAILABLE,
                           tuple(key.to_xdr_bytes() for key in arm.evicted_keys))


def read_eviction_keys(connection, reset_date, ledger_sequence):
    """Read the field from the retained original XDR for exactly one ledger.

    Missing rows are unavailable, but malformed bytes and identity errors
    are errors, not missing data or unsupported historical fields.
    """
    row = connection.execute(
        "SELECT close_meta FROM ingested_ledgers WHERE reset_date = %s AND sequence = %s",
        (reset_date, ledger_sequence)).fetchone()
    if row is None:
        return eviction_keys(None)
    payload = bytes(row[0])
    record = xdr.LedgerCloseMeta.from_xdr_bytes(payload)
    if record.to_xdr_bytes() != payload:
        raise ValueError("Noncanonical stored ledger close metadata")
    if record.v not in (0, 1, 2):
        raise ValueError("Unsupported LedgerCloseMeta version")
    arm = getattr(record, f"v{record.v}")
    if arm.ledger_header.header.ledger_seq.uint32 != ledger_sequence:
        raise ValueError("Stored ledger sequence does not match requested ledger")
    return eviction_keys(record)
