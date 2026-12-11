"""Worker heartbeat and processing-throughput monitoring regressions."""

import contextlib
import datetime
import importlib.util
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("import_alerts", ROOT / "tools/imports/alerts.py")
alerts = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(alerts)


class WorkerMonitoringTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "jobs.sqlite"
        self.state = Path(directory.name) / "monitor.json"
        with contextlib.closing(sqlite3.connect(self.database)) as db, db:
            db.execute("""CREATE TABLE import_jobs (id INTEGER PRIMARY KEY, state TEXT,
                next_object INTEGER, total_objects INTEGER, lease_expires_at REAL)""")
        self.now = 100
        self.notify = Mock()

    def job(self, job_id):
        with contextlib.closing(sqlite3.connect(self.database)) as db, db:
            db.execute("INSERT INTO import_jobs VALUES (?, 'running', 1, 5, 200)", (job_id,))

    def worker_table(self):
        with contextlib.closing(sqlite3.connect(self.database)) as db, db:
            db.execute("""CREATE TABLE import_workers (
                worker_id TEXT PRIMARY KEY, heartbeat_seconds INTEGER NOT NULL,
                registered_at INTEGER NOT NULL, heartbeat_at INTEGER NOT NULL,
                stopped_at INTEGER)""")

    def worker(self, worker_id, *, registered_at, heartbeat_at, stopped_at=None):
        with contextlib.closing(sqlite3.connect(self.database)) as db, db:
            db.execute("INSERT INTO import_workers VALUES (?, 10, ?, ?, ?)",
                       (worker_id, registered_at, heartbeat_at, stopped_at))

    def metric(self, job_id, rate, *, recorded_at=None):
        if recorded_at is None:
            recorded_at = datetime.datetime.fromtimestamp(
                self.now - 5, datetime.timezone.utc).isoformat()
        snapshot = {
            "schema": "stellar-testnet-job-metrics-v1", "job_id": job_id,
            "state": "running", "recorded_at": recorded_at,
            "objects_per_second": rate, "estimated_remaining_seconds": 12,
            "checkpointed_objects": 1, "remaining_objects": 4,
        }
        with contextlib.closing(sqlite3.connect(self.database)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS import_job_metrics "
                       "(job_id INTEGER PRIMARY KEY, snapshot TEXT NOT NULL)")
            db.execute("INSERT OR REPLACE INTO import_job_metrics VALUES (?,?)",
                       (job_id, json.dumps(snapshot)))

    def scan(self, *, minimum_throughput=0.0):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = alerts.monitor(self.database, self.state, 60, "operator@example.org",
                                    clock=lambda: self.now, notify=self.notify,
                                    minimum_throughput=minimum_throughput)
        return result, json.loads(output.getvalue())

    def test_stale_latest_worker_alerts_and_new_registration_clears_it(self):
        self.job(1)
        self.worker_table()
        self.worker("a" * 32, registered_at=60, heartbeat_at=60)
        result, report = self.scan()
        self.assertEqual(result, 1)
        self.assertEqual(report["worker_heartbeats"]["status"], "stale")
        self.assertEqual(report["alerts"][0]["kind"], "import-worker-heartbeat-stale")
        self.assertEqual(report["alerts"][0]["heartbeat_age_seconds"], 40)
        self.assertEqual(report["alerts"][0]["heartbeat_interval_seconds"], 10)
        self.assertEqual(self.scan()[0], 1)
        self.notify.assert_called_once()

        self.worker("b" * 32, registered_at=99, heartbeat_at=100)
        result, report = self.scan()
        self.assertEqual(result, 0)
        self.assertEqual(report["worker_heartbeats"]["status"], "online")
        self.assertEqual(report["alerts"], [])
        self.assertEqual(self.notify.call_count, 1)

    def test_unconfigured_and_stopped_worker_states_are_not_reported_healthy(self):
        _, report = self.scan()
        self.assertEqual(report["worker_heartbeats"], {
            "configured": False, "status": "unknown", "workers": []
        })
        self.worker_table()
        self.worker("c" * 32, registered_at=90, heartbeat_at=90, stopped_at=95)
        _, report = self.scan()
        self.assertEqual(report["worker_heartbeats"]["status"], "stopped")
        self.assertEqual(report["worker_heartbeats"]["workers"][0]["status"], "stopped")

    def test_missing_worker_heartbeat_alerts_when_work_is_active(self):
        self.job(1)
        result, report = self.scan()
        self.assertEqual(result, 1)
        self.assertEqual(report["worker_heartbeats"]["status"], "unknown")
        self.assertEqual(report["alerts"], [{
            "kind": "import-worker-heartbeat-missing",
            "worker_status": "unknown",
            "queued_jobs": 0,
            "active_jobs": 1,
        }])
        self.notify.assert_called_once()

    def test_stopped_worker_heartbeat_alerts_when_work_is_queued(self):
        with contextlib.closing(sqlite3.connect(self.database)) as db, db:
            db.execute("INSERT INTO import_jobs VALUES (1, 'queued', 0, 5, NULL)")
        self.worker_table()
        self.worker("d" * 32, registered_at=90, heartbeat_at=90, stopped_at=95)
        result, report = self.scan()
        self.assertEqual(result, 1)
        self.assertEqual(report["worker_heartbeats"]["status"], "stopped")
        self.assertEqual(report["alerts"][0]["kind"], "import-worker-heartbeat-missing")
        self.assertEqual(report["alerts"][0]["worker_status"], "stopped")
        self.assertEqual(report["alerts"][0]["queued_jobs"], 1)
        self.assertEqual(report["alerts"][0]["active_jobs"], 0)

    def test_newest_stopped_worker_does_not_mask_an_older_live_worker(self):
        self.worker_table()
        self.worker("e" * 32, registered_at=90, heartbeat_at=100)
        self.worker("f" * 32, registered_at=99, heartbeat_at=99, stopped_at=100)
        _, report = self.scan()
        self.assertEqual(report["worker_heartbeats"]["status"], "online")
        self.assertEqual(report["alerts"], [])

    def test_newest_stopped_worker_does_not_mask_an_older_stale_worker(self):
        self.worker_table()
        self.worker("a" * 32, registered_at=90, heartbeat_at=60)
        self.worker("b" * 32, registered_at=99, heartbeat_at=99, stopped_at=100)
        result, report = self.scan()
        self.assertEqual(result, 1)
        self.assertEqual(report["worker_heartbeats"]["status"], "stale")
        self.assertEqual(report["alerts"][0]["kind"], "import-worker-heartbeat-stale")
        self.assertEqual(report["alerts"][0]["worker_id"], "a" * 32)

    def test_fresh_claim_rates_aggregate_and_low_rate_alerts_are_configurable(self):
        self.worker_table()
        self.worker("healthy-worker", registered_at=100, heartbeat_at=100)
        self.job(1)
        self.job(2)
        self.metric(1, 0.25)
        self.metric(2, 1.5)
        result, report = self.scan(minimum_throughput=0.5)
        throughput = report["throughput"]
        self.assertEqual(result, 1)
        self.assertEqual(throughput["active_jobs"], 2)
        self.assertEqual(throughput["measured_jobs"], 2)
        self.assertEqual(throughput["aggregate_objects_per_second"], 1.75)
        self.assertEqual([item["objects_per_second"] for item in throughput["jobs"]],
                         [0.25, 1.5])
        self.assertEqual([alert["kind"] for alert in report["alerts"]],
                         ["import-throughput-low"])
        self.assertEqual(self.notify.call_args.args[1][0]["job_id"], 1)

    def test_stale_and_malformed_snapshots_do_not_contribute_to_throughput(self):
        self.worker_table()
        self.worker("healthy-worker", registered_at=100, heartbeat_at=100)
        self.job(1)
        self.job(2)
        old = datetime.datetime.fromtimestamp(
            self.now - 61, datetime.timezone.utc).isoformat()
        self.metric(1, 0.5, recorded_at=old)
        self.metric(2, 1.5)
        with contextlib.closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE import_job_metrics SET snapshot = '{bad' WHERE job_id = 2")
        result, report = self.scan(minimum_throughput=0.1)
        throughput = report["throughput"]
        self.assertEqual(result, 0)
        self.assertEqual(throughput["stale_measurements"], 1)
        self.assertEqual(throughput["unavailable_measurements"], 1)
        self.assertEqual(throughput["measured_jobs"], 0)
        self.assertIsNone(throughput["aggregate_objects_per_second"])

    def test_threshold_rejects_negative_and_nonfinite_values(self):
        for value in (-1, float("nan"), float("inf"), True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                alerts.monitor(self.database, self.state, 60, clock=lambda: self.now,
                               notify=self.notify, minimum_throughput=value)


if __name__ == "__main__":
    unittest.main()
