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


# Track immutable logical byte/count growth, not mutable decoder projections
# or physical storage usage. A NULL source key identifies an upgrade baseline.
GROWTH_FIELDS = FIELDS[:4]
GROWTH_COLUMNS = ", ".join(GROWTH_FIELDS)
GROWTH_SCHEMA = """CREATE TABLE ingested_archive_growth (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    reset_date DATE NOT NULL,
    source_key TEXT,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    batch_count BIGINT NOT NULL CHECK (batch_count >= 0),
    compressed_bytes BIGINT NOT NULL CHECK (compressed_bytes >= 0),
    ledger_count BIGINT NOT NULL CHECK (ledger_count >= 0),
    close_meta_bytes BIGINT NOT NULL CHECK (close_meta_bytes >= 0)
)"""


def add_counts(connection, reset, counts, source_key):
    """Commit a growth delta together with the source and statistics inserts."""
    if any(counts):
        connection.execute(UPSERT, (reset, *counts))
    if any(counts[:4]):
        connection.execute(
            f"INSERT INTO ingested_archive_growth (reset_date, source_key, {GROWTH_COLUMNS}) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (reset, source_key, *counts[:4]),
        )


def initialize_statistics(connection):
    """Backfill once after ledger count projection, under both source-table locks."""
    if connection.execute(
            "SELECT to_regclass('ingested_archive_statistics')").fetchone()[0] is None:
        connection.execute(SCHEMA)
        populate_statistics(connection)
    if connection.execute(
            "SELECT to_regclass('ingested_archive_growth')").fetchone()[0] is None:
        connection.execute(GROWTH_SCHEMA)
        connection.execute(
            f"INSERT INTO ingested_archive_growth (reset_date, {GROWTH_COLUMNS}) "
            f"SELECT reset_date, {GROWTH_COLUMNS} FROM ingested_archive_statistics "
            "ORDER BY reset_date"
        )


def read_import_growth(connection, *, limit=100, before=None):
    """Read a bounded page of retained growth deltas and a consistent total."""
    if type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError("Invalid growth history limit")
    if before is not None and (type(before) is not int or not 1 <= before < 2**63):
        raise ValueError("Invalid growth history cursor")
    # A single statement obtains both the cumulative totals and page from the
    # same PostgreSQL snapshot, including under READ COMMITTED isolation.
    totals = ", ".join(f"coalesce(sum({field}), 0) AS {field}" for field in GROWTH_FIELDS)
    rows = connection.execute(
        f"WITH totals AS (SELECT {totals} FROM ingested_archive_growth), "
        "page AS (SELECT * FROM ingested_archive_growth "
        "WHERE (%s::bigint IS NULL OR id < %s::bigint) ORDER BY id DESC LIMIT %s) "
        f"SELECT page.id, page.reset_date, page.source_key, page.recorded_at, "
        + ", ".join(f"page.{field}" for field in GROWTH_FIELDS) + ", "
        + ", ".join(f"totals.{field}" for field in GROWTH_FIELDS)
        + " FROM totals LEFT JOIN page ON TRUE ORDER BY page.id DESC",
        (before, before, limit + 1),
    ).fetchall()
    result = {"totals": dict(zip(GROWTH_FIELDS, map(int, rows[0][8:]))),
              "entries": [], "next_before": None}
    for event_id, reset, key, recorded, *values in rows[:limit]:
        if event_id is not None:
            result["entries"].append({"id": event_id, "reset_date": reset.isoformat(),
                                      "source_key": key, "recorded_at": recorded.isoformat(),
                                      "kind": "baseline" if key is None else "import",
                                      "growth": dict(zip(GROWTH_FIELDS, values[:4]))})
    if len(rows) > limit:
        result["next_before"] = result["entries"][-1]["id"]
    return result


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
