"""Incremental statistics for the transactional raw archive, by reset."""

from stellar_sdk import xdr

from ledger_order import _envelopes, _operations, ledger_protocol_version

FIELDS = ("batch_count", "compressed_bytes", "ledger_count", "close_meta_bytes",
          "transaction_count", "operation_count")

SCHEMA = """CREATE TABLE ingested_archive_statistics (
    reset_date DATE PRIMARY KEY,
    batch_count BIGINT NOT NULL CHECK (batch_count >= 0),
    compressed_bytes BIGINT NOT NULL CHECK (compressed_bytes >= 0),
    ledger_count BIGINT NOT NULL CHECK (ledger_count >= 0),
    close_meta_bytes BIGINT NOT NULL CHECK (close_meta_bytes >= 0),
    transaction_count BIGINT NOT NULL CHECK (transaction_count >= 0),
    operation_count BIGINT NOT NULL CHECK (operation_count >= 0)
)"""

# Fixed identifiers, not interpolated user input.
COLUMNS = ", ".join(FIELDS)
UPSERT = (
    f"INSERT INTO ingested_archive_statistics (reset_date, {COLUMNS}) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s) "
    "ON CONFLICT (reset_date) DO UPDATE SET " +
    ", ".join(f"{field} = ingested_archive_statistics.{field} + EXCLUDED.{field}"
              for field in FIELDS)
)


def ledger_counts(record, payload_size):
    """Count recorded processing entries and submitted operations, not effects."""
    ledger_protocol_version(record)  # Reject unsupported metadata discriminants.
    arm = getattr(record, f"v{record.v}")
    return (1, payload_size, len(arm.tx_processing),
            sum(len(_operations(envelope)) for envelope in _envelopes(record, arm)))


def add_counts(connection, reset, counts):
    """Apply a batch delta inside the same transaction as the source inserts."""
    if any(counts):
        connection.execute(UPSERT, (reset, *counts))


def initialize_statistics(connection):
    """Backfill once. Caller holds exclusive locks on both ingestion tables."""
    if connection.execute(
            "SELECT to_regclass('ingested_archive_statistics')").fetchone()[0] is not None:
        return
    connection.execute(SCHEMA)
    totals = {}
    for reset, count, size in connection.execute(
            "SELECT reset_date, count(*), sum(artifact_size) "
            "FROM ingested_batches GROUP BY reset_date"):
        totals[reset] = [count, int(size), 0, 0, 0, 0]
    # Stream existing XDR rows rather than materializing all records in memory.
    with connection.cursor(name="archive_statistics_backfill") as cursor:
        cursor.execute("SELECT reset_date, sequence, close_meta, protocol_version "
                       "FROM ingested_ledgers ORDER BY reset_date, sequence")
        for reset, sequence, raw, version in cursor:
            payload = bytes(raw)
            record = xdr.LedgerCloseMeta.from_xdr_bytes(payload)
            if (record.to_xdr_bytes() != payload or ledger_protocol_version(record) != version
                    or getattr(record, f"v{record.v}").ledger_header.header.ledger_seq.uint32 != sequence):
                raise ValueError("Invalid stored ledger during statistics backfill")
            counts = totals.setdefault(reset, [0] * len(FIELDS))
            for i, value in enumerate(ledger_counts(record, len(payload)), 2):
                counts[i] += value
    for reset, counts in sorted(totals.items()):
        add_counts(connection, reset, counts)


def read_archive_statistics(connection):
    """Read maintained counts without scanning ledger XDR or batch tables."""
    rows = connection.execute(
        f"SELECT reset_date, {COLUMNS} FROM ingested_archive_statistics ORDER BY reset_date")
    return [{"reset_date": reset.isoformat(), **dict(zip(FIELDS, values))}
            for reset, *values in rows]
