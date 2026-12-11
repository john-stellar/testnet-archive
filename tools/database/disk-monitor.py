#!/usr/bin/env python3
"""Measure PostgreSQL database allocation and emit capacity alerts."""

from datetime import datetime, timezone
from pathlib import Path
import json
import os
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

from tools.database.pool import connect_utc

DSN_SETTING = "TESTNET_ARCHIVE_DB_DISK_MONITOR_DSN"
LIMIT_SETTING = "TESTNET_ARCHIVE_DB_DISK_LIMIT_BYTES"
WARNING_SETTING = "TESTNET_ARCHIVE_DB_DISK_WARNING_PERCENT"
MAX_BYTES = 2**63 - 1


def _integer(environ, setting, *, default=None, minimum, maximum):
    value = environ.get(setting, default)
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,19}", value):
        raise ValueError(setting + " must be a decimal integer")
    number = int(value)
    if not minimum <= number <= maximum:
        raise ValueError(setting + " is out of range")
    return number


def database_dsn(environ, *, parse=None):
    """Require an explicit remote, certificate-verified monitoring identity."""
    dsn = environ.get(DSN_SETTING)
    if not isinstance(dsn, str) or not dsn.strip() or "\x00" in dsn:
        raise ValueError(DSN_SETTING + " is required")
    if parse is None:
        from psycopg.conninfo import conninfo_to_dict
        parse = conninfo_to_dict
    try:
        settings = parse(dsn)
        hosts = settings.get("host", "").split(",")
        if (not all(host and not host.startswith(("/", "@")) for host in hosts)
                or not settings.get("dbname") or not settings.get("user")
                or settings.get("sslmode") != "verify-full"
                or "service" in settings):
            raise ValueError
    except Exception:
        # Never include libpq diagnostics or connection strings in an error.
        raise ValueError(
            DSN_SETTING + " requires an explicit remote host, database, user, "
            "and sslmode=verify-full"
        ) from None
    return dsn


def policy(environ):
    """Read the configured database capacity and warning threshold."""
    limit_bytes = _integer(environ, LIMIT_SETTING, minimum=1, maximum=MAX_BYTES)
    warning_percent = _integer(
        environ, WARNING_SETTING, default="80", minimum=1, maximum=99,
    )
    return limit_bytes, warning_percent


def assess(database, database_bytes, limit_bytes, warning_percent, *, observed_at=None):
    """Build a bounded report and exact threshold alerts for one database."""
    if not isinstance(database, str) or not database:
        raise ValueError("Database name is invalid")
    if type(database_bytes) is not int or not 0 <= database_bytes <= MAX_BYTES:
        raise ValueError("Database size must be a nonnegative integer")
    if type(limit_bytes) is not int or not 1 <= limit_bytes <= MAX_BYTES:
        raise ValueError("Database limit must be a positive integer")
    if type(warning_percent) is not int or not 1 <= warning_percent <= 99:
        raise ValueError("Warning threshold must be an integer from 1 to 99")
    observed_at = datetime.now(timezone.utc) if observed_at is None else observed_at
    if (not isinstance(observed_at, datetime) or observed_at.tzinfo is None
            or observed_at.utcoffset() is None):
        raise ValueError("Observation time must be timezone-aware")

    alerts = []
    if database_bytes >= limit_bytes:
        alerts.append({"kind": "database-capacity", "severity": "critical"})
    elif database_bytes * 100 >= limit_bytes * warning_percent:
        alerts.append({"kind": "database-capacity", "severity": "warning"})

    return {
        "schema": "stellar-testnet-database-disk-usage-v1",
        "observed_at_utc": observed_at.astimezone(timezone.utc).isoformat(),
        "database": database,
        "database_bytes": database_bytes,
        "limit_bytes": limit_bytes,
        "remaining_bytes": max(0, limit_bytes - database_bytes),
        "usage_percent": round(database_bytes * 100 / limit_bytes, 2),
        "warning_percent": warning_percent,
        "alerts": alerts,
        "scope": (
            "pg_database_size(current_database()) measures files allocated to this "
            "database. It excludes WAL, other databases, backups, snapshots, and "
            "provider or host filesystem capacity."
        ),
    }


def measure(environ=None, *, connect=None, parse=None, now=None):
    """Read one database-size observation in a read-only, bounded transaction."""
    env = os.environ if environ is None else environ
    dsn = database_dsn(env, parse=parse)
    limit_bytes, warning_percent = policy(env)
    connector = connect_utc if connect is None else connect
    with connector(
        dsn, sslmode="verify-full", gssencmode="disable", connect_timeout=5,
    ) as connection:
        with connection.transaction():
            connection.execute("SET TRANSACTION READ ONLY")
            connection.execute("SET LOCAL statement_timeout = '5s'")
            row = connection.execute(
                "SELECT current_database(), pg_database_size(current_database())"
            ).fetchone()
    if not isinstance(row, (tuple, list)) or len(row) != 2:
        raise ValueError("Database size query returned an invalid row")
    observed_at = datetime.now(timezone.utc) if now is None else now()
    return assess(
        row[0], row[1], limit_bytes, warning_percent, observed_at=observed_at,
    )


def main():
    try:
        report = measure()
    except Exception as exc:
        # Driver diagnostics may contain connection details; expose only the class.
        print("Database disk assessment failed: " + type(exc).__name__, file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    for alert in report["alerts"]:
        print("ALERT: " + json.dumps(alert, sort_keys=True), file=sys.stderr)
    return 1 if report["alerts"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
