#!/usr/bin/env python3
"""Alert once for newly persisted failed archive-verification observations."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[1]))
import tools as _tools  # Configure grouped tool imports.

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import fcntl
import json
import os
from pathlib import Path
import sys
import tempfile

from database_pool import connect_public

SCHEMA = "stellar-testnet-verification-alert-state-v1"
REPORT_SCHEMA = "stellar-testnet-verification-alerts-v1"
CHECK_KINDS = {"byte_integrity", "ledger_sequences", "ledger_header_hashes"}
DEFAULT_WINDOW_SECONDS = 24 * 60 * 60
MIN_WINDOW_SECONDS = 60
MAX_WINDOW_SECONDS = 30 * 24 * 60 * 60
MAX_FAILURES = 10_000


def utc_datetime(value):
    """Require an aware timestamp and normalize it to UTC."""
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Verification timestamps must be timezone-aware")
    return value.astimezone(timezone.utc)


def load_state(path):
    """Read the last scan's bounded set of already reported failure IDs."""
    if path.is_symlink():
        raise ValueError("Monitor state must not be a symbolic link")
    if not path.exists():
        return set()
    if not path.is_file() or path.stat().st_size > 1_000_000:
        raise ValueError("Invalid verification monitor state file")
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Unable to read verification monitor state") from exc
    if (not isinstance(state, dict) or set(state) != {"schema", "last_scan_utc", "seen_failure_ids"}
            or state["schema"] != SCHEMA or not isinstance(state["last_scan_utc"], str)
            or not isinstance(state["seen_failure_ids"], list)
            or len(state["seen_failure_ids"]) > MAX_FAILURES
            or any(type(value) is not int or not 1 <= value <= 2**63 - 1
                   for value in state["seen_failure_ids"])):
        raise ValueError("Invalid verification monitor state")
    try:
        utc_datetime(datetime.fromisoformat(state["last_scan_utc"]))
    except ValueError as exc:
        raise ValueError("Invalid verification monitor state timestamp") from exc
    if len(set(state["seen_failure_ids"])) != len(state["seen_failure_ids"]):
        raise ValueError("Invalid verification monitor state IDs")
    return set(state["seen_failure_ids"])


def save_state(path, observed_at, seen_ids):
    """Atomically publish a private state snapshot after a successful scan."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    state = {
        "schema": SCHEMA,
        "last_scan_utc": observed_at.isoformat(),
        "seen_failure_ids": sorted(seen_ids),
    }
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     delete=False) as output:
        temporary = Path(output.name)
        try:
            os.fchmod(output.fileno(), 0o600)
            json.dump(state, output, sort_keys=True, separators=(",", ":"))
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
            output.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def read_failures(connection, start, end):
    """Read bounded, non-sensitive failure metadata from a read-only snapshot."""
    rows = connection.execute(
        """SELECT id, check_kind, checked_at
           FROM archive_internal.archive_verification_results
           WHERE outcome = 'failed' AND checked_at >= %s AND checked_at <= %s
           ORDER BY checked_at, id
           LIMIT %s""",
        (start, end, MAX_FAILURES + 1),
    ).fetchall()
    if len(rows) > MAX_FAILURES:
        raise ValueError("Too many failed verification observations in the monitoring window")

    validated = []
    for row in rows:
        if not isinstance(row, (tuple, list)) or len(row) != 3:
            raise ValueError("Invalid verification observation row")
        identity, kind, checked_at = row
        checked_at = utc_datetime(checked_at)
        if (type(identity) is not int or not 1 <= identity <= 2**63 - 1
                or kind not in CHECK_KINDS or not start <= checked_at <= end):
            raise ValueError("Invalid verification observation row")
        validated.append((identity, kind, checked_at))
    if len({row[0] for row in validated}) != len(validated):
        raise ValueError("Duplicate verification observation IDs")
    return validated


def monitor(dsn, state_path, window_seconds=DEFAULT_WINDOW_SECONDS, *,
            connect=connect_public, clock=lambda: datetime.now(timezone.utc)):
    """Report newly observed failures without exposing object identifiers or details."""
    if not isinstance(dsn, str) or not dsn.strip():
        raise ValueError("A read-only PostgreSQL connection is required")
    if (type(window_seconds) is not int
            or not MIN_WINDOW_SECONDS <= window_seconds <= MAX_WINDOW_SECONDS):
        raise ValueError("Monitoring window must be between 60 and 2592000 seconds")
    if not isinstance(state_path, Path):
        state_path = Path(state_path)

    now = utc_datetime(clock())
    start = now - timedelta(seconds=window_seconds)
    state_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock_path = state_path.with_name(state_path.name + ".lock")
    if lock_path.is_symlink():
        raise ValueError("Monitor lock must not be a symbolic link")
    with lock_path.open("a", encoding="utf-8") as lock:
        os.fchmod(lock.fileno(), 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        previously_seen = load_state(state_path)
        with connect(dsn) as connection:
            with connection.transaction():
                connection.execute(
                    "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                rows = read_failures(connection, start, now)

        current_ids = {row[0] for row in rows}
        new_rows = [row for row in rows if row[0] not in previously_seen]
        recent_counts = Counter(row[1] for row in rows)
        new_counts = Counter(row[1] for row in new_rows)
        alerts = [
            {"kind": "verification-failed", "check_kind": kind, "count": count}
            for kind, count in sorted(new_counts.items())
        ]
        save_state(state_path, now, current_ids)

    if new_rows:
        status = "new-failures"
    elif rows:
        status = "previously-reported-failures"
    else:
        status = "no-failed-observations"
    return {
        "schema": REPORT_SCHEMA,
        "observed_at_utc": now.isoformat(),
        "window_seconds": window_seconds,
        "status": status,
        "failed_attempts_in_window": len(rows),
        "new_failed_attempts": len(new_rows),
        "recent_by_check_kind": dict(sorted(recent_counts.items())),
        "new_by_check_kind": dict(sorted(new_counts.items())),
        "alerts": alerts,
    }


def main(argv=None, *, environ=None, connect=connect_public, clock=lambda: datetime.now(timezone.utc)):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True,
                        help="Private path for the deduplication state file")
    parser.add_argument("--window-seconds", type=int, default=DEFAULT_WINDOW_SECONDS)
    args = parser.parse_args(argv)
    if not MIN_WINDOW_SECONDS <= args.window_seconds <= MAX_WINDOW_SECONDS:
        parser.error("window-seconds must be between 60 and 2592000")
    env = os.environ if environ is None else environ
    dsn = env.get("ARCHIVE_EVIDENCE_DSN")
    if not dsn:
        print("ALERT: verification monitoring is not configured: ARCHIVE_EVIDENCE_DSN is missing",
              file=sys.stderr)
        return 2
    try:
        report = monitor(dsn, args.state, args.window_seconds, connect=connect, clock=clock)
    except Exception as exc:
        # Never expose connection strings, SQL parameters, or database diagnostics.
        print("ALERT: verification monitoring failed: " + type(exc).__name__, file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True), flush=True)
    for alert in report["alerts"]:
        print("ALERT: " + json.dumps(alert, sort_keys=True), file=sys.stderr)
    return 1 if report["new_failed_attempts"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
