"""Transactional PostgreSQL ingestion of verified, reset-qualified Galexie batches."""

import argparse
from pathlib import Path
import tempfile

from database_pool import connect_utc

import testnet_archive as archive
import testnet_backref as backref
from ledger_order import ledger_protocol_version
from archive_statistics import (add_counts, initialize_statistics, ledger_counts,
                                read_archive_statistics)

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
        PRIMARY KEY (reset_date, sequence)
    )""",
)


def require_idle(connection):
    from psycopg.pq import TransactionStatus
    if connection.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("Ingestion requires an idle connection")


def initialize(connection):
    require_idle(connection)
    with connection.transaction():
        for statement in SCHEMA:
            connection.execute(statement)
        # Existing installations predate the projected version. Lock before
        # backfilling from canonical XDR; never infer versions from dates.
        connection.execute("LOCK TABLE ingested_batches, ingested_ledgers IN ACCESS EXCLUSIVE MODE")
        connection.execute("""ALTER TABLE ingested_ledgers ADD COLUMN IF NOT EXISTS
            protocol_version BIGINT CHECK (protocol_version BETWEEN 0 AND 4294967295)""")
        from stellar_sdk import xdr
        while True:
            rows = connection.execute("""SELECT reset_date, sequence, close_meta
                FROM ingested_ledgers WHERE protocol_version IS NULL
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
                connection.execute("""UPDATE ingested_ledgers SET protocol_version = %s
                    WHERE reset_date = %s AND sequence = %s""", (version, reset, sequence))
        connection.execute("ALTER TABLE ingested_ledgers ALTER COLUMN protocol_version SET NOT NULL")
        initialize_statistics(connection)


def ingest(connection, artifact, manifest, *, max_compressed_bytes=1024**3,
           max_decoded_bytes=archive.DEFAULT_DECODED_LIMIT):
    """Publish a complete batch or nothing, including on late XDR or SQL failure."""
    require_idle(connection)
    if type(max_compressed_bytes) is not int or max_compressed_bytes <= 0:
        raise ValueError("Invalid compressed byte limit")
    # Freeze the bytes that are checked and decoded, not a mutable input path.
    with tempfile.TemporaryDirectory(prefix="ledger-ingestion-") as directory:
        staged = Path(directory) / "artifact"
        staged_manifest = Path(directory) / "manifest.json"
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
        identity = (first, last, metadata["artifact_sha256"], metadata["artifact_size_bytes"])
        with connection.transaction():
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
                raise ValueError("Conflicting ingested batch identity")

            delta = [inserted_batch, identity[3] * inserted_batch, 0, 0, 0, 0]

            def store(record):
                arm = getattr(record, f"v{record.v}")
                sequence = arm.ledger_header.header.ledger_seq.uint32
                payload = record.to_xdr_bytes()
                version = ledger_protocol_version(record)
                inserted = connection.execute(
                    """INSERT INTO ingested_ledgers (reset_date, sequence, close_meta, protocol_version)
                       VALUES (%s, %s, %s, %s)
                       ON CONFLICT (reset_date, sequence) DO NOTHING""",
                    (reset, sequence, payload, version)).rowcount
                saved = connection.execute(
                    """SELECT close_meta, protocol_version FROM ingested_ledgers
                       WHERE reset_date = %s AND sequence = %s FOR UPDATE""",
                    (reset, sequence)).fetchone()
                if saved is None or bytes(saved[0]) != payload or saved[1] != version:
                    raise ValueError(f"Conflicting reset-qualified ledger {sequence}")
                if inserted:
                    for i, value in enumerate(ledger_counts(record, len(payload)), 2):
                        delta[i] += value

            archive.verify_sequences(staged, first, last, max_decoded_bytes,
                                     on_record=store)
            add_counts(connection, reset, delta)
        # The outer transaction has committed before the caller sees success.
        return {"reset_date": reset, "source_key": key,
                "ledger_count": last - first + 1}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--initialize", action="store_true")
    actions.add_argument("--statistics", action="store_true")
    parser.add_argument("--artifact", type=Path)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args(argv)
    if args.initialize or args.statistics:
        if args.artifact or args.manifest:
            parser.error("Run initialization or statistics separately from ingestion")
    elif not args.artifact or not args.manifest:
        parser.error("Supply an artifact and manifest")
    import psycopg
    import json
    try:
        # libpq configuration is supplied by the operator, not by CLI secrets.
        with connect_utc() as connection:
            if args.initialize:
                initialize(connection)
            elif args.statistics:
                print(json.dumps(read_archive_statistics(connection)))
            else:
                print(json.dumps(ingest(connection, args.artifact, args.manifest)))
    except (OSError, ValueError, psycopg.Error):
        parser.exit(1, "Database initialization or batch ingestion failed\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
