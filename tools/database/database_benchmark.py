"""Measure representative archive PostgreSQL reads on disposable synthetic data."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
from datetime import date
import hashlib
import json
import math
import statistics
import sys
from time import perf_counter_ns
from uuid import uuid4

from database_migrations import migrate
from database_pool import connect_utc

RESET = date(2025, 6, 18)
OTHER = date(2025, 8, 14)
GROUPS = 128
PAGE = 50


def digest(value):
    return hashlib.sha256(str(value).encode("ascii")).digest()


def nearest_rank(samples, fraction):
    if not samples or not 0 < fraction <= 1:
        raise ValueError("Invalid percentile input")
    return sorted(samples)[math.ceil(len(samples) * fraction) - 1]


def validate_size(rows, repeats):
    if not 128 <= rows <= 1_000_000 or not 3 <= repeats <= 1000:
        raise ValueError("Use 128–1000000 ledgers per reset and 3–1000 repeats")


def seed(db, rows):
    # Two resets deliberately reuse ledger sequences and transaction hashes.
    db.execute("""CREATE TABLE benchmark_fixture AS
        SELECT r.reset_date, s AS ledger_sequence,
               sha256(convert_to(s::text, 'UTF8')) AS tx_hash,
               sha256(convert_to(mod(s, 128)::text, 'UTF8')) AS entity,
               convert_to(r.reset_date::text || ':' || s::text, 'UTF8') AS header
        FROM (VALUES (DATE '2025-06-18'), (DATE '2025-08-14')) AS r(reset_date)
        CROSS JOIN generate_series(2, %s) AS s""", (rows + 1,))
    db.execute("""INSERT INTO archive_ledger_headers
        (reset_date, ledger_sequence, ledger_hash, previous_ledger_hash,
         close_time, ledger_version, header_xdr)
        SELECT reset_date, ledger_sequence, sha256(header), tx_hash,
               ledger_sequence * 5, 23, header FROM benchmark_fixture""")
    db.execute("""INSERT INTO transaction_envelopes
        (reset_date, ledger_sequence, transaction_index, transaction_hash, envelope_xdr)
        SELECT reset_date, ledger_sequence, 0, tx_hash, decode('00000000','hex')
        FROM benchmark_fixture""")
    db.execute("""INSERT INTO transaction_results
        (reset_date, ledger_sequence, transaction_index, result_xdr)
        SELECT reset_date, ledger_sequence, 0, decode('00000000','hex')
        FROM benchmark_fixture""")
    # These identifiers are fixed, trusted source literals, never CLI inputs.
    for kind, column, expression in (
        ("account", "account_id", "entity"),
        ("asset", "asset_key", "'credit:USD:' || encode(entity, 'hex')"),
        ("contract", "contract_id", "entity"),
    ):
        db.execute(f"""INSERT INTO {kind}_ledger_activity
            (reset_date, ledger_sequence, {column})
            SELECT reset_date, ledger_sequence, {expression} FROM benchmark_fixture""")
        db.execute(f"""INSERT INTO {kind}_transaction_activity
            (reset_date, ledger_sequence, transaction_index, {column})
            SELECT reset_date, ledger_sequence, 0, {expression} FROM benchmark_fixture""")
    db.execute("""INSERT INTO archive_contract_events
        (reset_date, ledger_sequence, transaction_index, event_stream,
         event_index, event_type, contract_id, event_xdr)
        SELECT reset_date, ledger_sequence, 0, 'transaction', 0, 1, entity,
               decode('00000000','hex') FROM benchmark_fixture""")
    db.execute("DROP TABLE benchmark_fixture")
    for table in ("archive_ledger_headers", "transaction_envelopes", "transaction_results",
                  "account_ledger_activity", "account_transaction_activity",
                  "asset_ledger_activity", "asset_transaction_activity",
                  "contract_ledger_activity", "contract_transaction_activity",
                  "archive_contract_events"):
        db.execute("ANALYZE " + table)


def workloads(rows):
    target = rows // 2 + 2
    group = target % GROUPS
    history = [(s, 0) for s in range(rows + 1, 1, -1)
               if s % GROUPS == group][:PAGE]
    yield ("ledger-point",
           """SELECT ledger_sequence FROM archive_ledger_headers
              WHERE reset_date = %s AND ledger_sequence = %s""",
           (RESET, target), [(target,)])
    yield ("ledger-time-range",
           """SELECT ledger_sequence FROM archive_ledger_headers
              WHERE reset_date = %s AND close_time BETWEEN %s AND %s
              ORDER BY close_time, ledger_sequence LIMIT 50""",
           (RESET, target * 5, (target + 49) * 5),
           [(s,) for s in range(target, min(target + PAGE, rows + 2))])
    yield ("transaction-hash",
           """SELECT e.reset_date, e.ledger_sequence, e.transaction_index, r.result_xdr
              FROM transaction_envelopes e JOIN transaction_results r
              USING (reset_date, ledger_sequence, transaction_index)
              WHERE e.transaction_hash = %s ORDER BY e.reset_date, e.ledger_sequence,
              e.transaction_index""",
           (digest(target),), [(d, target, 0, bytes(4)) for d in (RESET, OTHER)])
    for kind, column, entity in (
        ("account", "account_id", digest(group)),
        ("asset", "asset_key", "credit:USD:" + digest(group).hex()),
        ("contract", "contract_id", digest(group)),
    ):
        yield (kind + "-history",
               f"""SELECT ledger_sequence, transaction_index
                   FROM {kind}_transaction_activity
                   WHERE reset_date = %s AND {column} = %s
                   ORDER BY ledger_sequence DESC, transaction_index DESC LIMIT 50""",
               (RESET, entity), history)
    yield ("contract-events",
           """SELECT ledger_sequence, transaction_index FROM archive_contract_events
              WHERE reset_date = %s AND contract_id = %s AND event_stream = 'transaction'
              ORDER BY ledger_sequence DESC, transaction_index DESC, event_index DESC LIMIT 50""",
           (RESET, digest(group)), history)


def measure(db, workload, repeats):
    name, query, params, expected = workload
    # Warm the query once, then measure complete fetches on the same connection.
    # Every sample must return the exact independently computed ordered result.
    def fetch():
        actual = db.execute(query, params, prepare=False).fetchall()
        if actual != expected:
            raise ValueError("Unexpected benchmark result: " + name)

    fetch()
    samples = []
    for _ in range(repeats):
        start = perf_counter_ns()
        fetch()
        samples.append((perf_counter_ns() - start) / 1_000_000)
    plan = db.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query,
                      params, prepare=False).fetchone()[0][0]
    return {"query": name, "rows_returned": len(expected), "samples_ms": samples,
            "p50_ms": statistics.median(samples), "p95_ms": nearest_rank(samples, .95),
            "explain": plan}


def benchmark(db, rows=10000, repeats=20):
    """Create and remove only a newly generated schema on a disposable DB."""
    from psycopg import sql

    validate_size(rows, repeats)
    if not db.autocommit:
        raise ValueError("Benchmark requires an autocommit connection")
    schema = sql.Identifier("benchmark_" + uuid4().hex)
    # The CLI owns this connection. Restore search_path even on failure.
    original_path = db.execute("SHOW search_path").fetchone()[0]
    original_timeout = db.execute("SHOW statement_timeout").fetchone()[0]
    db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
    try:
        db.execute(sql.SQL("SET search_path TO {}").format(schema))
        db.execute("SET statement_timeout = '120s'")
        versions = migrate(db)
        seed(db, rows)
        return {"format_version": 1, "postgres_version": db.info.server_version,
                "migration_version": versions[-1], "ledgers_per_reset": rows,
                "reset_count": 2, "repeats": repeats, "warmup_count": 1,
                "workloads": [measure(db, item, repeats) for item in workloads(rows)]}
    finally:
        db.execute("SELECT set_config('statement_timeout', %s, false)", (original_timeout,))
        db.execute("SELECT set_config('search_path', %s, false)", (original_path,))
        db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic", action="store_true",
                        help="confirm the configured database is disposable")
    parser.add_argument("--rows", type=int, default=10000, help="ledgers per reset")
    parser.add_argument("--repeats", type=int, default=20)
    args = parser.parse_args()
    if not args.synthetic:
        parser.error("Use --synthetic with an isolated disposable database")
    import psycopg
    try:
        validate_size(args.rows, args.repeats)
        with connect_utc(autocommit=True) as db:
            report = benchmark(db, args.rows, args.repeats)
        print(json.dumps(report, indent=2, allow_nan=False))
    except (OSError, ValueError, psycopg.Error):
        # Do not expose connection configuration or arbitrary server errors.
        print("Synthetic database benchmark failed.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
