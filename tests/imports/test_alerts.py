"""Offline import monitoring, notification, and deployment regressions."""

import configparser
import contextlib
import importlib.util
import json
import io
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("import_alerts", ROOT / "tools/imports/alerts.py")
alerts = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(alerts)


class ImportAlertsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.database, self.state = root / "jobs.sqlite", root / "monitor.json"
        with contextlib.closing(sqlite3.connect(self.database)) as db, db:
            db.execute("""CREATE TABLE import_jobs (id INTEGER PRIMARY KEY, state TEXT,
                       next_object INTEGER, total_objects INTEGER, lease_expires_at REAL,
                       objects TEXT, lease_token TEXT)""")
            db.execute("""CREATE TABLE import_workers (
                       worker_id TEXT PRIMARY KEY, heartbeat_seconds INTEGER NOT NULL,
                       registered_at INTEGER NOT NULL, heartbeat_at INTEGER NOT NULL,
                       stopped_at INTEGER)""")
            db.execute("INSERT INTO import_workers VALUES ('test-worker', 30, 100, 100, NULL)")
        self.notify = Mock()
        self.now = 100
        self.stdout, self.stderr = io.StringIO(), io.StringIO()
        for redirect, stream in ((contextlib.redirect_stdout, self.stdout),
                                 (contextlib.redirect_stderr, self.stderr)):
            self.addCleanup(stream.close)
            context = redirect(stream)
            context.__enter__()
            self.addCleanup(context.__exit__, None, None, None)

    def row(self, job_id, state, cursor=0, expires=None):
        with contextlib.closing(sqlite3.connect(self.database)) as db, db:
            db.execute("INSERT OR REPLACE INTO import_jobs VALUES (?,?,?,?,?,?,?)",
                       (job_id, state, cursor, 5, expires, "private object", "private token"))

    def attempt(self, job_id, object_index, started_at, *, retry=False, outcome="succeeded"):
        with contextlib.closing(sqlite3.connect(self.database)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS import_job_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER NOT NULL,
                object_index INTEGER NOT NULL,
                started_at REAL NOT NULL,
                finished_at REAL,
                retry INTEGER NOT NULL,
                outcome TEXT NOT NULL
            )""")
            db.execute("""INSERT INTO import_job_attempts
                (job_id, object_index, started_at, finished_at, retry, outcome)
                VALUES (?, ?, ?, ?, ?, ?)""",
                       (job_id, object_index, started_at,
                        None if outcome == "running" else started_at + 1,
                        int(retry), outcome))

    def scan(self, recipient="operator@example.org", *, queue_depth_threshold=100,
             **rate_options):
        return alerts.monitor(self.database, self.state, 60, recipient,
                              clock=lambda: self.now, notify=self.notify,
                              queue_depth_threshold=queue_depth_threshold,
                              **rate_options)

    def test_failure_and_expiry_notify_once_even_after_restart(self):
        self.row(1, "failed")
        self.row(2, "running", expires=100)
        self.row(3, "paused")
        self.row(4, "completed")
        before = self.database.read_bytes()
        self.assertEqual(self.scan(), 1)
        self.assertEqual(self.scan(), 1)
        self.notify.assert_called_once()
        payload = self.notify.call_args.args[1]
        self.assertEqual([a["kind"] for a in payload], ["import-failed", "import-lease-expired"])
        self.assertNotIn("private", str(payload))
        self.assertEqual(before, self.database.read_bytes())
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o600)

    def test_renewed_lease_does_not_hide_stall_and_progress_rearms(self):
        self.row(1, "running", expires=200)
        self.assertEqual(self.scan(), 0)
        self.now = 160
        self.row(1, "running", expires=300)
        self.assertEqual(self.scan(), 1)
        self.assertEqual(self.notify.call_args.args[1][0]["kind"], "import-stalled")
        self.now = 170
        self.row(1, "running", cursor=1, expires=400)
        self.assertEqual(self.scan(), 0)
        self.now = 230
        self.assertEqual(self.scan(), 1)
        self.assertEqual(self.notify.call_count, 2)

    def test_queued_stall_and_pause_do_not_leak_observations(self):
        self.row(1, "queued")
        self.assertEqual(self.scan(), 0)
        self.now = 160
        self.assertEqual(self.scan(), 1)
        self.row(1, "paused")
        self.assertEqual(self.scan(), 0)
        self.row(1, "queued")
        self.assertEqual(self.scan(), 0)

    def test_queue_depth_alerts_once_and_rearms_after_backlog_clears(self):
        for job_id in (1, 2, 3):
            self.row(job_id, "queued")
        self.assertEqual(self.scan(queue_depth_threshold=2), 1)
        self.assertEqual(self.notify.call_args.args[1], [{
            "kind": "import-queue-depth", "queue_depth": 3, "threshold": 2
        }])
        self.assertEqual(self.scan(queue_depth_threshold=2), 1)
        self.notify.assert_called_once()

        self.row(3, "paused")
        self.assertEqual(self.scan(queue_depth_threshold=2), 0)
        self.row(4, "queued")
        self.assertEqual(self.scan(queue_depth_threshold=2), 1)
        self.assertEqual(self.notify.call_count, 2)

    def test_queue_depth_threshold_is_strict_and_excludes_paused_and_active_jobs(self):
        self.row(1, "queued")
        self.row(2, "paused")
        self.row(3, "running", expires=200)
        self.assertEqual(self.scan(queue_depth_threshold=1), 0)
        self.row(4, "queued")
        self.assertEqual(self.scan(queue_depth_threshold=1), 1)
        self.assertEqual(self.notify.call_args.args[1], [{
            "kind": "import-queue-depth", "queue_depth": 2, "threshold": 1
        }])

    def test_failed_delivery_retries_and_recipient_change_rearms(self):
        self.row(1, "failed")
        self.notify.side_effect = subprocess.TimeoutExpired("sendmail", 30)
        with self.assertRaises(subprocess.TimeoutExpired):
            self.scan()
        self.notify.side_effect = None
        self.assertEqual(self.scan(), 1)
        self.assertEqual(self.scan("other@example.org"), 1)
        self.assertEqual(self.notify.call_count, 3)

    def test_no_recipient_still_reports_and_later_email_is_sent(self):
        self.row(1, "failed")
        self.assertEqual(self.scan(None), 1)
        self.notify.assert_not_called()
        self.assertEqual(self.scan(), 1)
        self.notify.assert_called_once()

    def test_cli_uses_shared_administrator_recipient(self):
        self.row(1, "failed")
        args = ["--database", str(self.database), "--state", str(self.state)]
        with patch.dict("os.environ", {"ARCHIVE_ADMIN_NOTIFICATION_EMAIL": "operator@example.org"}):
            with patch.object(alerts, "mail_alerts") as notify:
                self.assertEqual(alerts.main(args), 1)
        notify.assert_called_once()
        self.assertEqual(notify.call_args.args[0], "operator@example.org")
        self.assertEqual(notify.call_args.args[1][0]["kind"], "import-failed")

    def test_missing_database_is_not_created_and_bad_recipient_is_rejected(self):
        missing = self.database.with_name("missing.sqlite")
        args = ["--database", str(missing), "--state", str(self.state)]
        self.assertEqual(alerts.main(args), 2)
        self.assertFalse(missing.exists())
        with self.assertRaises(SystemExit) as raised:
            alerts.main(["--database", str(missing), "--state", str(self.state),
                         "--queue-depth-threshold", "0"])
        self.assertEqual(raised.exception.code, 2)
        with self.assertRaises(SystemExit) as raised:
            alerts.main(args + ["--recipient", "a@example.org\nBcc: b@example.org"])
        self.assertEqual(raised.exception.code, 2)

    def test_failure_and_retry_rates_alert_and_report_recent_attempts(self):
        for index in range(10):
            outcome = ("failed" if index == 0 else
                       "interrupted" if index == 1 else "succeeded")
            self.attempt(index + 1, index, self.now - index,
                         retry=index < 3, outcome=outcome)
        self.assertEqual(self.scan(
            rate_window_seconds=60,
            minimum_attempts=10,
            failure_rate_threshold=0.2,
            retry_rate_threshold=0.3,
        ), 1)
        kinds = {alert["kind"] for alert in self.notify.call_args.args[1]}
        self.assertEqual(kinds, {"import-failure-rate", "import-retry-rate"})
        report = json.loads(self.stdout.getvalue().splitlines()[-1])
        self.assertEqual(report["attempt_rates"], {
            "window_seconds": 60,
            "minimum_attempts": 10,
            "attempts": 10,
            "failed_attempts": 1,
            "interrupted_attempts": 1,
            "failure_attempts": 2,
            "retry_attempts": 3,
            "in_progress_attempts": 0,
            "failure_rate": 0.2,
            "retry_rate": 0.3,
            "failure_rate_threshold": 0.2,
            "retry_rate_threshold": 0.3,
        })

    def test_attempt_rates_ignore_old_attempts_and_wait_for_minimum_sample(self):
        for index in range(3):
            self.attempt(index + 1, index, 0, retry=True, outcome="failed")
        for index in range(4):
            self.attempt(index + 4, index, self.now - index,
                         retry=True, outcome="failed")
        options = {
            "rate_window_seconds": 60,
            "minimum_attempts": 5,
            "failure_rate_threshold": 0.2,
            "retry_rate_threshold": 0.25,
        }
        self.assertEqual(self.scan(**options), 0)
        report = json.loads(self.stdout.getvalue().splitlines()[-1])
        self.assertEqual(report["attempt_rates"]["attempts"], 4)
        self.attempt(8, 4, self.now, retry=True, outcome="failed")
        self.assertEqual(self.scan(**options), 1)
        self.assertEqual(self.notify.call_count, 1)

    def test_sendmail_uses_fixed_command_and_sanitized_payload(self):
        with patch("tools.admin.notifications.subprocess.run") as run:
            alerts.mail_alerts("operator@example.org", [{"job_id": 1}])
        self.assertEqual(run.call_args.args[0], ["/usr/sbin/sendmail", "-oi", "-t"])
        self.assertIn("To: operator@example.org\n", run.call_args.kwargs["input"])
        self.assertTrue(run.call_args.kwargs["check"])

    def test_service_and_timer_match_persistent_worker(self):
        cfg = configparser.ConfigParser(interpolation=None)
        cfg.read(ROOT / "deploy/systemd/testnet-archive-import-alerts.service")
        self.assertIn("--database %S/testnet-archive/import-jobs.sqlite", cfg["Service"]["ExecStart"])
        self.assertEqual(cfg["Service"]["UMask"], "0077")
        self.assertIn("--rate-window-seconds 3600", cfg["Service"]["ExecStart"])
        self.assertIn("--minimum-attempts 10", cfg["Service"]["ExecStart"])
        self.assertIn("--failure-rate-threshold 0.1", cfg["Service"]["ExecStart"])
        self.assertIn("--retry-rate-threshold 0.25", cfg["Service"]["ExecStart"])
        cfg.read(ROOT / "deploy/systemd/testnet-archive-import-alerts.timer")
        self.assertEqual(cfg["Timer"]["OnCalendar"], "*:0/5")
        self.assertTrue(cfg["Timer"].getboolean("Persistent"))


if __name__ == "__main__":
    unittest.main()
