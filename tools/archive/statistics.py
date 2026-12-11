"""Incremental statistics for the transactional raw archive, by reset."""

FIELDS = ("batch_count", "compressed_bytes", "ledger_count", "close_meta_bytes",
          "transaction_count", "operation_count", "contract_event_count")

SCHEMA = """CREATE TABLE ingested_archive_statistics (
    reset_date DATE PRIMARY KEY,
    batch_count BIGINT NOT NULL CHECK (batch_count >= 0),
    compressed_bytes BIGINT NOT NULL CHECK (compressed_bytes >= 0),
    ledger_count BIGINT NOT NULL CHECK (ledger_count >= 0),
    close_meta_bytes BIGINT NOT NULL CHECK (close_meta_bytes >= 0),
    transaction_count BIGINT NOT NULL CHECK (transaction_count >= 0),
    operation_count BIGINT NOT NULL CHECK (operation_count >= 0),
    contract_event_count BIGINT NOT NULL CHECK (contract_event_count >= 0)
)"""

COLUMNS = ", ".join(FIELDS)
UPSERT = (
    f"INSERT INTO ingested_archive_statistics (reset_date, {COLUMNS}) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
    "ON CONFLICT (reset_date) DO UPDATE SET " +
    ", ".join(f"{field} = ingested_archive_statistics.{field} + EXCLUDED.{field}"
              for field in FIELDS)
)


def add_counts(connection, reset, counts):
    """Apply a batch delta inside the same transaction as the source inserts."""
    if any(counts):
        connection.execute(UPSERT, (reset, *counts))


def initialize_statistics(connection):
    """Backfill once after ledger count projection, under both source-table locks."""
    if connection.execute(
            "SELECT to_regclass('ingested_archive_statistics')").fetchone()[0] is not None:
        return
    connection.execute(SCHEMA)
    populate_statistics(connection)


def rebuild_statistics(connection):
    """Replace only derived totals, under the caller's source and statistics locks."""
    connection.execute("DELETE FROM ingested_archive_statistics")
    populate_statistics(connection)


def populate_statistics(connection):
    # The writer has already validated and projected the per-ledger counts.
    # Aggregate existing rows without transferring or decoding their XDR.
    connection.execute("""
        INSERT INTO ingested_archive_statistics
        WITH batches AS (
            SELECT reset_date, count(*) AS batch_count,
                   sum(artifact_size) AS compressed_bytes
            FROM ingested_batches GROUP BY reset_date
        ), ledgers AS (
            SELECT reset_date, count(*) AS ledger_count,
                   sum(octet_length(close_meta)) AS close_meta_bytes,
                   sum(transaction_count) AS transaction_count,
                   sum(operation_count) AS operation_count,
                   sum(contract_event_count) AS contract_event_count
            FROM ingested_ledgers GROUP BY reset_date
        )
        SELECT reset_date, coalesce(batch_count, 0), coalesce(compressed_bytes, 0),
               coalesce(ledger_count, 0), coalesce(close_meta_bytes, 0),
               coalesce(transaction_count, 0), coalesce(operation_count, 0),
               coalesce(contract_event_count, 0)
        FROM batches FULL JOIN ledgers USING (reset_date)
    """)


def read_archive_statistics(connection):
    """Read maintained counts without scanning ledger XDR or batch tables."""
    rows = connection.execute(
        f"SELECT reset_date, {COLUMNS} FROM ingested_archive_statistics ORDER BY reset_date")
    return [{"reset_date": reset.isoformat(), **dict(zip(FIELDS, values))}
            for reset, *values in rows]
