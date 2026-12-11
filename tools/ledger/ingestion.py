"""Transactional PostgreSQL ingestion of verified, reset-qualified Galexie batches."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
from datetime import timezone
from pathlib import Path
import tempfile

from database_pool import connect_utc

import testnet_archive as archive
import testnet_backref as backref
from ledger_header_hash import validate_ledger_hash
from ledger_order import ledger_protocol_version, ordered_transactions
from ingestion_evidence import verify_available
from archive_statistics import (add_counts, initialize_statistics, read_archive_statistics,
                                rebuild_statistics)
from historical_quarantine import ConflictingHistoricalRecord, quarantine_rejected

# Version the materialized ledger projections and statistics, not the source
# XDR, network protocol, SQL migration sequence, or decoder package itself.
PROJECTION_VERSION = 1


class ProjectionVersionMismatch(RuntimeError):
    """Maintenance is required; the original evidence is not in conflict."""


def stored_projection_version(connection):
    row = connection.execute(
        "SELECT version FROM ingested_projection_version WHERE singleton"
    ).fetchone()
    if row is None:
        raise ProjectionVersionMismatch("Missing derived projection version")
    return row[0]


def projection_status(connection):
    require_idle(connection)
    with connection.transaction():
        return {"stored_version": stored_projection_version(connection),
                "supported_version": PROJECTION_VERSION}


SCHEMA = (
    """CREATE TABLE IF NOT EXISTS ingested_batches (
        reset_date DATE NOT NULL,
        source_key TEXT NOT NULL,
        first_ledger BIGINT NOT NULL,
        last_ledger BIGINT NOT NULL,
        artifact_sha256 TEXT NOT NULL,
        artifact_size BIGINT NOT NULL CHECK (artifact_size > 0),
        PRIMARY KEY (reset_date, source_key),
        CHECK (first_ledger BETWEEN 2 AND last_ledger
               AND last_ledger <= 4294967295)
    )""",
    """CREATE TABLE IF NOT EXISTS ingested_ledgers (
        reset_date DATE NOT NULL,
        sequence BIGINT NOT NULL CHECK (sequence BETWEEN 2 AND 4294967295),
        close_meta BYTEA NOT NULL,
        protocol_version BIGINT NOT NULL CHECK (protocol_version BETWEEN 0 AND 4294967295),
        transaction_count BIGINT NOT NULL CHECK (transaction_count >= 0),
        operation_count BIGINT NOT NULL CHECK (operation_count >= 0),
        contract_event_count BIGINT NOT NULL CHECK (contract_event_count >= 0),
        PRIMARY KEY (reset_date, sequence)
    )""",
    """CREATE INDEX IF NOT EXISTS ingested_batches_reset_range_idx
        ON ingested_batches (reset_date, first_ledger, last_ledger)""",
)


# Bound both buffered rows and XDR bytes; a single large ledger is still
# accepted within the artifact's existing decoded limit.
INSERT_CHUNK_ROWS = 128
INSERT_CHUNK_BYTES = 8 * 1024 * 1024


def insert_ledger_chunk(connection, reset, rows):
    """Insert and verify a chunk, returning only newly inserted sequences."""
    if not rows:
        return []
    sequences, payloads, versions, transactions, operations, events = map(list, zip(*rows))
    inserted = connection.execute(
        """INSERT INTO ingested_ledgers
               (reset_date, sequence, close_meta, protocol_version,
                transaction_count, operation_count, contract_event_count)
           SELECT %s, sequence, close_meta, protocol_version,
                  transaction_count, operation_count, contract_event_count
           FROM unnest(%s::bigint[], %s::bytea[], %s::bigint[],
                       %s::bigint[], %s::bigint[], %s::bigint[])
               AS incoming(sequence, close_meta, protocol_version,
                           transaction_count, operation_count, contract_event_count)
           ORDER BY sequence
           ON CONFLICT (reset_date, sequence) DO NOTHING
           RETURNING sequence""",
        (reset, sequences, payloads, versions, transactions, operations, events)).fetchall()
    # A separate READ COMMITTED statement sees concurrent insert winners.
    saved = connection.execute(
        """SELECT sequence, close_meta, protocol_version, transaction_count,
                  operation_count, contract_event_count FROM ingested_ledgers
           WHERE reset_date = %s AND sequence = ANY(%s::bigint[])
           ORDER BY sequence FOR UPDATE""",
        (reset, sequences)).fetchall()
    by_sequence = {row[0]: (bytes(row[1]), *row[2:]) for row in saved}
    for sequence, *values in rows:
        if by_sequence.get(sequence) != tuple(values):
            raise ConflictingHistoricalRecord(f"Conflicting reset-qualified ledger {sequence}")
    return [row[0] for row in inserted]


def require_idle(connection):
    from psycopg.pq import TransactionStatus
    if connection.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("Ingestion requires an idle connection")


def ledger_counts(record):
    """Count recorded transaction positions, submitted operations, and committed events."""
    transactions = ordered_transactions(record)
    return (len(transactions), sum(len(tx.operations) for tx in transactions),
            sum(len(tx.events) for tx in transactions))


def archive_summary(connection):
    """Read a consistent snapshot of committed imported records, not source ranges."""
    require_idle(connection)
    with connection.transaction():
        as_of, *counts = connection.execute("""
            SELECT statement_timestamp(), coalesce(sum(ledger_count), 0),
                   coalesce(sum(transaction_count), 0),
                   coalesce(sum(operation_count), 0),
                   coalesce(sum(contract_event_count), 0)
            FROM ingested_archive_statistics
        """).fetchone()
        totals = dict(zip(("ledgers", "transactions", "operations", "contract_events"),
                          map(int, counts)))
        if any(not 0 <= value <= 2**53 - 1 for value in totals.values()):
            raise ValueError("Archive total exceeds public JSON safe integer range")
        return {"schema": "stellar-testnet-import-totals-v1",
                "as_of": as_of.astimezone(timezone.utc).isoformat(),
                "totals": totals}


def initialize(connection):
    require_idle(connection)
    with connection.transaction():
        for statement in SCHEMA:
            connection.execute(statement)
        # Existing installations predate the projected version. Lock before
        # backfilling from canonical XDR; never infer versions from dates.
        connection.execute("LOCK TABLE ingested_batches, ingested_ledgers IN ACCESS EXCLUSIVE MODE")
        connection.execute("""CREATE TABLE IF NOT EXISTS ingested_projection_version (
            singleton BOOLEAN PRIMARY KEY CHECK (singleton),
            version INTEGER NOT NULL CHECK (version >= 0)
        )""")
        # A nonempty legacy database is unversioned until explicitly rebuilt.
        connection.execute("""INSERT INTO ingested_projection_version
            SELECT TRUE, CASE WHEN EXISTS (SELECT 1 FROM ingested_ledgers)
                OR EXISTS (SELECT 1 FROM ingested_batches) THEN 0 ELSE %s END
            ON CONFLICT (singleton) DO NOTHING""", (PROJECTION_VERSION,))
        if stored_projection_version(connection) > PROJECTION_VERSION:
            raise ProjectionVersionMismatch("Database projections require newer software")
        connection.execute("""ALTER TABLE ingested_ledgers ADD COLUMN IF NOT EXISTS
            protocol_version BIGINT CHECK (protocol_version BETWEEN 0 AND 4294967295)""")
        for column in ("transaction_count", "operation_count", "contract_event_count"):
            connection.execute(f"""ALTER TABLE ingested_ledgers ADD COLUMN IF NOT EXISTS
                {column} BIGINT CHECK ({column} >= 0)""")
        from stellar_sdk import xdr
        while True:
            rows = connection.execute("""SELECT reset_date, sequence, close_meta
                FROM ingested_ledgers WHERE protocol_version IS NULL
                    OR transaction_count IS NULL OR operation_count IS NULL
                    OR contract_event_count IS NULL
                ORDER BY reset_date, sequence LIMIT 256""").fetchall()
            if not rows:
                break
            for reset, sequence, raw in rows:
                payload = bytes(raw)
                record = xdr.LedgerCloseMeta.from_xdr_bytes(payload)
                version = ledger_protocol_version(record)
                header = getattr(record, f"v{record.v}").ledger_header.header
                if record.to_xdr_bytes() != payload or header.ledger_seq.uint32 != sequence:
                    raise ValueError("Invalid stored ledger during protocol version backfill")
                connection.execute("""UPDATE ingested_ledgers SET protocol_version = %s,
                    transaction_count = %s, operation_count = %s, contract_event_count = %s
                    WHERE reset_date = %s AND sequence = %s""",
                    (version, *ledger_counts(record), reset, sequence))
        for column in ("protocol_version", "transaction_count", "operation_count",
                       "contract_event_count"):
            connection.execute(f"ALTER TABLE ingested_ledgers ALTER COLUMN {column} SET NOT NULL")
        initialize_statistics(connection)


def rebuild_derived(connection):
    """Correct cached projections using only retained, reset-qualified XDR."""
    require_idle(connection)
    from stellar_sdk import xdr

    checked = corrected = 0
    with connection.transaction():
        # Serialize with ingestion in its existing table order. Ordinary
        # readers continue to see the previously committed projections.
        connection.execute("LOCK TABLE ingested_batches, ingested_ledgers, "
                           "ingested_archive_statistics IN SHARE ROW EXCLUSIVE MODE")
        if stored_projection_version(connection) > PROJECTION_VERSION:
            raise ProjectionVersionMismatch("Refusing to downgrade database projections")
        # A server-side cursor limits client buffering to one ledger, even
        # for a large archive. No source identity or evidence column is written.
        with connection.cursor(name="rebuild_derived_ledgers") as rows:
            rows.itersize = 1
            rows.execute("""SELECT reset_date, sequence, close_meta, protocol_version,
                        transaction_count, operation_count, contract_event_count
                FROM ingested_ledgers ORDER BY reset_date, sequence""")
            for reset, sequence, raw, *previous in rows:
                payload = bytes(raw)
                record = xdr.LedgerCloseMeta.from_xdr_bytes(payload)
                header = validate_ledger_hash(record)
                if (record.to_xdr_bytes() != payload
                        or header["ledger_sequence"] != sequence):
                    raise ValueError("Invalid stored ledger during derived rebuild")
                values = (ledger_protocol_version(record), *ledger_counts(record))
                checked += 1
                if values != tuple(previous):
                    connection.execute("""UPDATE ingested_ledgers SET protocol_version = %s,
                        transaction_count = %s, operation_count = %s, contract_event_count = %s
                        WHERE reset_date = %s AND sequence = %s""",
                        (*values, reset, sequence))
                    corrected += 1
        # Recompute totals even when only the aggregate cache was incorrect.
        rebuild_statistics(connection)
        connection.execute("UPDATE ingested_projection_version SET version = %s WHERE singleton",
                           (PROJECTION_VERSION,))
    return {"ledgers_checked": checked, "ledgers_corrected": corrected}


def ingest(connection, artifact, manifest, *, max_compressed_bytes=1024**3,
           max_decoded_bytes=archive.DEFAULT_DECODED_LIMIT,
           pin_catalog=None, pin_catalog_sha256=None, checkpoint=None):
    """Publish a complete batch or nothing, including on late XDR or SQL failure."""
    require_idle(connection)
    if type(max_compressed_bytes) is not int or max_compressed_bytes <= 0:
        raise ValueError("Invalid compressed byte limit")
    if type(max_decoded_bytes) is not int or max_decoded_bytes < 12:
        raise ValueError("decoded byte limit must be at least 12")
    quarantine_parent = Path(artifact).parent
    # Freeze the bytes that are checked and decoded, not a mutable input path.
    with tempfile.TemporaryDirectory(prefix="ledger-ingestion-") as directory:
        staged = Path(directory) / Path(artifact).name
        staged_manifest = staged.with_name(staged.name + ".backref.json")
        with Path(artifact).open("rb") as source, staged.open("wb") as target:
            size = 0
            while chunk := source.read(1024 * 1024):
                size += len(chunk)
                if size > max_compressed_bytes:
                    raise ValueError("Compressed artifact exceeds limit")
                target.write(chunk)
        with Path(manifest).open("rb") as source:
            raw = source.read(archive.MAX_MANIFEST_BYTES + 1)
        if len(raw) > archive.MAX_MANIFEST_BYTES:
            raise ValueError("Manifest exceeds limit")
        staged_manifest.write_bytes(raw)
        with quarantine_rejected(quarantine_parent, staged, staged_manifest):
            metadata = backref.verify(staged, staged_manifest)
            reset = metadata["reset_date"]
            prefix = "s3://aws-public-blockchain/" + archive.PREFIX + reset + "/"
            if not metadata["source_uri"].startswith(prefix):
                raise ValueError("Expected reset-qualified Galexie source")
            relative = metadata["source_uri"][len(prefix):]
            key, first, last = archive.object_key(reset, relative)
            if (metadata["ledger_range"] != {"first": first, "last": last}
                    or metadata["artifact_name"] != Path(relative).name
                    or Path(artifact).name != Path(relative).name):
                raise ValueError("Manifest identity does not match Galexie object")
        evidence = verify_available(staged, staged_manifest, metadata, relative,
                                    max_decoded_bytes, pin_catalog=pin_catalog,
                                    pin_catalog_sha256=pin_catalog_sha256,
                                    checkpoint=checkpoint)
        identity = (first, last, metadata["artifact_sha256"], metadata["artifact_size_bytes"])
        with quarantine_rejected(quarantine_parent, staged, staged_manifest):
            with connection.transaction():
                # Match the rebuild's lock order, while allowing concurrent
                # ordinary imports. A version mismatch is not bad source evidence.
                connection.execute("LOCK TABLE ingested_batches IN ROW EXCLUSIVE MODE")
                if stored_projection_version(connection) != PROJECTION_VERSION:
                    raise ProjectionVersionMismatch(
                        "Derived projection version mismatch; initialize and rebuild with supported software")
                # Claim the immutable batch identity before writing ledger rows.
                inserted_batch = connection.execute(
                    """INSERT INTO ingested_batches VALUES (%s, %s, %s, %s, %s, %s)
                       ON CONFLICT (reset_date, source_key) DO NOTHING""",
                    (reset, key, *identity)).rowcount
                current = connection.execute(
                    """SELECT first_ledger, last_ledger, artifact_sha256, artifact_size
                       FROM ingested_batches WHERE reset_date = %s AND source_key = %s
                       FOR UPDATE""", (reset, key)).fetchone()
                if current != identity:
                    raise ConflictingHistoricalRecord("Conflicting ingested batch identity")

                delta = [inserted_batch, identity[3] * inserted_batch, 0, 0, 0, 0, 0]

                rows = []
                buffered_bytes = 0

                def flush():
                    nonlocal buffered_bytes
                    if rows:
                        inserted = set(insert_ledger_chunk(connection, reset, rows))
                        for sequence, payload, version, *counts in rows:
                            if sequence in inserted:
                                for i, value in enumerate((1, len(payload), *counts), 2):
                                    delta[i] += value
                        rows.clear()
                        buffered_bytes = 0

                def store(record):
                    nonlocal buffered_bytes
                    validate_ledger_hash(record)
                    arm = getattr(record, f"v{record.v}")
                    sequence = arm.ledger_header.header.ledger_seq.uint32
                    payload = record.to_xdr_bytes()
                    version = ledger_protocol_version(record)
                    counts = ledger_counts(record)
                    if rows and buffered_bytes + len(payload) > INSERT_CHUNK_BYTES:
                        flush()
                    rows.append((sequence, payload, version, *counts))
                    buffered_bytes += len(payload)
                    if (len(rows) >= INSERT_CHUNK_ROWS
                            or buffered_bytes >= INSERT_CHUNK_BYTES):
                        flush()

                archive.verify_sequences(staged, first, last, max_decoded_bytes,
                                         on_record=store)
                flush()
                add_counts(connection, reset, delta)
        # The outer transaction has committed before the caller sees success.
        return {"reset_date": reset, "source_key": key,
                "ledger_count": last - first + 1, "independent_verification": evidence}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--initialize", action="store_true")
    mode.add_argument("--summary", action="store_true", help="Emit imported record totals as JSON")
    mode.add_argument("--statistics", action="store_true", help="Emit per-reset statistics as JSON")
    mode.add_argument("--projection-version", action="store_true",
                      help="Report stored and supported derived database versions")
    mode.add_argument("--rebuild-derived", action="store_true",
                      help="Recompute derived ledger fields and totals from retained XDR")
    parser.add_argument("--artifact", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--pin-catalog", type=Path)
    parser.add_argument("--pin-catalog-sha256")
    parser.add_argument("--checkpoint-reset")
    parser.add_argument("--checkpoint-ledger", type=int)
    parser.add_argument("--checkpoint-hash")
    args = parser.parse_args(argv)
    checkpoint = (args.checkpoint_reset, args.checkpoint_ledger, args.checkpoint_hash)
    if any(value is not None for value in checkpoint):
        if any(value is None for value in checkpoint):
            parser.error("Supply all three checkpoint arguments")
    else:
        checkpoint = None
    if (args.pin_catalog is None) != (args.pin_catalog_sha256 is None):
        parser.error("Supply both pin catalog arguments")
    if (args.initialize or args.summary or args.statistics or args.rebuild_derived
            or args.projection_version):
        if args.artifact or args.manifest or args.pin_catalog or checkpoint:
            parser.error("Run maintenance or summary separately from ingestion")
    elif not args.artifact or not args.manifest:
        parser.error("Supply an artifact and manifest")
    import psycopg
    import json
    try:
        # libpq configuration is supplied by the operator, not by CLI secrets.
        with connect_utc() as connection:
            if args.initialize:
                initialize(connection)
            elif args.rebuild_derived:
                print(json.dumps(rebuild_derived(connection)))
            elif args.projection_version:
                print(json.dumps(projection_status(connection)))
            elif args.summary:
                print(json.dumps(archive_summary(connection)))
            elif args.statistics:
                print(json.dumps(read_archive_statistics(connection)))
            else:
                print(json.dumps(ingest(connection, args.artifact, args.manifest,
                                        pin_catalog=args.pin_catalog,
                                        pin_catalog_sha256=args.pin_catalog_sha256,
                                        checkpoint=checkpoint)))
    except ProjectionVersionMismatch as exc:
        parser.exit(1, str(exc) + "\n")
    except (OSError, ValueError, psycopg.Error):
        parser.exit(1, "Database initialization or batch ingestion failed\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
