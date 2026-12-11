"""Exercise bounded, read-only monitoring of persisted verification failures."""
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "verification_alerts", ROOT / "tools" / "verification-alerts.py")
alerts = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(alerts)

NOW = datetime(2026, 12, 11, 21, 0, tzinfo=timezone.utc)


class Cursor:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows


class FakeConnection:
    def __init__(self, rows):
        self.rows = rows
        self.statements = []

    @contextmanager
    def transaction(self):
        yield self

    def execute(self, statement, params=None):
        self.statements.append((statement, params))
        if statement.startswith("SET TRANSACTION"):
            return Cursor([])
        start, end, limit = params
        rows = [row for row in self.rows
                if not isinstance(row[2], datetime) or row[2].tzinfo is None
                or start <= row[2] <= end]
        rows.sort(key=lambda row: (row[2], row[0]))
        return Cursor(rows[:limit])


class VerificationAlertsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name) / "state" / "verification-alerts.json"
        self.rows = [
            (11, "byte_integrity", NOW - timedelta(minutes=5)),
            (12, "ledger_sequences", NOW - timedelta(minutes=4)),
            (13, "ledger_sequences", NOW - timedelta(minutes=3)),
        ]
        self.connection = FakeConnection(self.rows)
        self.connect_calls = []

        @contextmanager
        def connect(dsn):
            self.connect_calls.append(dsn)
            yield self.connection

        self.connect = connect

    def run_monitor(self):
        return alerts.monitor("postgresql://read-only.example/archive", self.state,
                              3600, connect=self.connect, clock=lambda: NOW)

    def test_new_failures_are_reported_once_and_grouped_by_check_kind(self):
        first = self.run_monitor()
        self.assertEqual(first["status"], "new-failures")
        self.assertEqual(first["failed_attempts_in_window"], 3)
        self.assertEqual(first["new_failed_attempts"], 3)
        self.assertEqual(first["new_by_check_kind"], {
            "byte_integrity": 1, "ledger_sequences": 2})
        self.assertEqual(first["alerts"], [
            {"kind": "verification-failed", "check_kind": "byte_integrity", "count": 1},
            {"kind": "verification-failed", "check_kind": "ledger_sequences", "count": 2},
        ])
        state = json.loads(self.state.read_text())
        self.assertEqual(state["seen_failure_ids"], [11, 12, 13])
        self.assertEqual(os.stat(self.state).st_mode & 0o777, 0o600)

        second = self.run_monitor()
        self.assertEqual(second["status"], "previously-reported-failures")
        self.assertEqual(second["failed_attempts_in_window"], 3)
        self.assertEqual(second["new_failed_attempts"], 0)
        self.assertEqual(second["alerts"], [])

        self.rows.append((14, "ledger_header_hashes", NOW - timedelta(minutes=1)))
        third = self.run_monitor()
        self.assertEqual(third["new_failed_attempts"], 1)
        self.assertEqual(third["new_by_check_kind"], {"ledger_header_hashes": 1})
        self.assertEqual(self.connect_calls, ["postgresql://read-only.example/archive"] * 3)

    def test_query_is_read_only_time_bounded_and_excludes_sensitive_fields(self):
        self.run_monitor()
        statement, params = self.connection.statements[1]
        self.assertIn("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY",
                      self.connection.statements[0][0])
        self.assertIn("SELECT id, check_kind, checked_at", statement)
        self.assertIn("FROM archive_internal.archive_verification_results", statement)
        self.assertIn("outcome = 'failed'", statement)
        self.assertIn("checked_at >= %s", statement)
        self.assertIn("checked_at <= %s", statement)
        self.assertIn("ORDER BY checked_at, id", statement)
        for private_field in ("archive_key", "artifact_sha256", "detail", "verifier_version"):
            self.assertNotIn(private_field, statement)
        self.assertEqual(params, (NOW - timedelta(seconds=3600), NOW, alerts.MAX_FAILURES + 1))

    def test_old_and_future_failures_are_not_reported(self):
        self.rows.extend([
            (14, "byte_integrity", NOW - timedelta(hours=2)),
            (15, "byte_integrity", NOW + timedelta(minutes=1)),
        ])
        report = self.run_monitor()
        self.assertEqual(report["failed_attempts_in_window"], 3)
        self.assertEqual(report["new_failed_attempts"], 3)

    def test_no_failures_prunes_expired_state(self):
        self.state.parent.mkdir()
        self.state.write_text(json.dumps({
            "schema": alerts.SCHEMA, "last_scan_utc": NOW.isoformat(),
            "seen_failure_ids": [99],
        }))
        self.rows.clear()
        report = self.run_monitor()
        self.assertEqual(report["status"], "no-failed-observations")
        self.assertEqual(report["failed_attempts_in_window"], 0)
        self.assertEqual(json.loads(self.state.read_text())["seen_failure_ids"], [])

    def test_invalid_observation_fails_closed_without_updating_state(self):
        self.rows[:] = [(11, "unknown_check", NOW)]
        with self.assertRaisesRegex(ValueError, "Invalid verification observation"):
            self.run_monitor()
        self.assertFalse(self.state.exists())

        self.rows[:] = [(11, "byte_integrity", NOW.replace(tzinfo=None))]
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            self.run_monitor()
        self.assertFalse(self.state.exists())

    def test_oversized_failure_window_does_not_publish_partial_state(self):
        self.rows[:] = [
            (index, "byte_integrity", NOW)
            for index in range(1, alerts.MAX_FAILURES + 2)
        ]
        with self.assertRaisesRegex(ValueError, "Too many failed"):
            self.run_monitor()
        self.assertFalse(self.state.exists())

    def test_corrupt_state_is_not_silently_reset(self):
        self.state.parent.mkdir()
        self.state.write_text("not json")
        with self.assertRaisesRegex(ValueError, "Unable to read verification monitor state"):
            self.run_monitor()
        self.assertEqual(self.connect_calls, [])

    def test_invalid_window_and_missing_dsn_fail_closed(self):
        for value in (True, 0, 59, alerts.MAX_WINDOW_SECONDS + 1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                alerts.monitor("postgresql://read-only.example/archive", self.state,
                               value, connect=self.connect, clock=lambda: NOW)
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            result = alerts.main(["--state", str(self.state)], environ={}, connect=self.connect)
        self.assertEqual(result, 2)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("ARCHIVE_EVIDENCE_DSN is missing", stderr.getvalue())

    def test_main_returns_nonzero_only_for_new_failures_and_hides_dsn(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            result = alerts.main(["--state", str(self.state), "--window-seconds", "3600"],
                                 environ={"ARCHIVE_EVIDENCE_DSN": "postgresql://private-secret"},
                                 connect=self.connect, clock=lambda: NOW)
        self.assertEqual(result, 1)
        self.assertNotIn("private-secret", stdout.getvalue() + stderr.getvalue())
        self.assertIn('"new_failed_attempts": 3', stdout.getvalue())
        self.assertIn("verification-failed", stderr.getvalue())

        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            result = alerts.main(["--state", str(self.state), "--window-seconds", "3600"],
                                 environ={"ARCHIVE_EVIDENCE_DSN": "postgresql://private-secret"},
                                 connect=self.connect)
        self.assertEqual(result, 0)
        self.assertIn('"new_failed_attempts": 0', stdout.getvalue())
        self.assertEqual(stderr.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
