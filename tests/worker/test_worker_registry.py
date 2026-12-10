"""Worker registration, durable liveness, and lifecycle regressions."""

import contextlib
import importlib.util
import io
import json
import signal
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.import_jobs import JobStore
from tools.worker_registry import WorkerRegistry, WorkerSession, main


class WorkerRegistryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.database = Path(folder.name) / "jobs.sqlite"
        self.store = JobStore(self.database)
        self.registry = WorkerRegistry(self.store)

    def test_read_only_inspection_and_legacy_queue(self):
        self.assertEqual(self.registry.list(), [])
        self.assertFalse(self.database.exists())
        self.store.enqueue({"scan_id": 1, "objects": [{"object_key": "a"}]})
        self.assertEqual(self.registry.list(), [])
        worker = self.registry.register()
        self.assertEqual(self.store.get(1)["state"], "queued")
        self.assertEqual(self.registry.list()[0]["worker_id"], worker)

    def test_distinct_registrations_and_stale_detection_after_restart(self):
        first = self.registry.register(10)
        second = self.registry.register(20)
        self.assertNotEqual(first, second)
        with self.store.connection(write=True) as db:
            db.execute("UPDATE import_workers SET registered_at = 1, heartbeat_at = 1 "
                       "WHERE worker_id = ?", (first,))
        reopened = WorkerRegistry(JobStore(self.database))
        rows = {row["worker_id"]: row for row in reopened.list()}
        self.assertEqual(rows[first]["status"], "stale")
        self.assertEqual(rows[second]["status"], "online")
        reopened.pulse(first)
        rows = {row["worker_id"]: row for row in reopened.list()}
        self.assertEqual(rows[first]["status"], "online")
        self.assertGreater(rows[first]["heartbeat_at"], 1)
        self.assertEqual(rows[first]["registered_at"], 1)
        reopened.stop(first)
        rows = {row["worker_id"]: row for row in reopened.list()}
        self.assertEqual(rows[first]["status"], "stopped")
        self.assertGreaterEqual(rows[first]["stopped_at"], rows[first]["heartbeat_at"])
        self.assertEqual(rows[second]["status"], "online")
        with self.assertRaises(RuntimeError):
            reopened.pulse(first)
        with self.assertRaises(RuntimeError):
            reopened.pulse("0" * 32)

    def test_bad_interval_and_limit(self):
        for value in (0, 301, True, 1.5):
            with self.assertRaises(ValueError):
                self.registry.register(value)
        self.assertFalse(self.database.exists())
        for value in (0, 1001, True, 1.5):
            with self.assertRaises(ValueError):
                self.registry.list(value)

    def test_session_pulses_while_processing_and_stops(self):
        pulse = threading.Event()
        session = WorkerSession(self.store, 1)
        original = session.registry.pulse

        def record(worker_id):
            original(worker_id)
            pulse.set()

        with patch.object(session.registry, "pulse", side_effect=record):
            with session:
                self.assertEqual(self.registry.list()[0]["status"], "online")
                self.assertTrue(pulse.wait(10), "Background heartbeat did not run")
                self.assertEqual(self.registry.list()[0]["status"], "online")
        self.assertFalse(session._thread.is_alive())
        self.assertEqual(self.registry.list()[0]["status"], "stopped")
        with self.assertRaises(RuntimeError):
            with session:
                self.fail("Stopped session was reused")

    def test_heartbeat_failure_surfaces_and_shutdown_is_persisted(self):
        failed = threading.Event()
        session = WorkerSession(self.store, 1)

        def fail(worker_id):
            failed.set()
            raise RuntimeError("private error")

        with patch.object(session.registry, "pulse", side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, "Worker heartbeat failed"):
                with session:
                    self.assertTrue(failed.wait(10))
        self.assertEqual(self.registry.list()[0]["status"], "stopped")

    def test_cli_reports_private_status_without_creating_database(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(main(["--database", str(self.database)]), 0)
        self.assertEqual(json.loads(output.getvalue()), {"workers": []})
        self.assertFalse(self.database.exists())

    @staticmethod
    def load_worker():
        path = Path(__file__).resolve().parents[2] / "tools" / "imports/import-job-worker.py"
        spec = importlib.util.spec_from_file_location("registered_import_worker", path)
        worker = importlib.util.module_from_spec(spec)
        # Other import-worker tests already put tools on sys.path through the
        # collector fixtures; make this standalone too.
        import sys
        with patch.object(sys, "path", [str(path.parent), *sys.path]):
            spec.loader.exec_module(worker)
        return worker

    def test_worker_cli_registers_during_work_and_on_idle(self):
        worker = self.load_worker()
        self.store.enqueue({"scan_id": 1, "objects": [{"object_key": "a"}]})
        observed = []

        def process(*args, **kwargs):
            observed.extend(self.registry.list())
            self.assertEqual(observed[-1]["status"], "online")

        # Observe the coordinator while its bounded child callback runs. The
        # collector itself now executes in a separate interpreter.
        args = ["--database", str(self.database), "--archive", str(self.database.parent)]
        with patch.object(worker, "run_bounded_object", side_effect=process), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(worker.main(args), 0)
            self.assertEqual(worker.main(args), 0)
        self.assertEqual(self.store.get(1)["state"], "completed")
        self.assertEqual(len(observed), 1)
        self.assertEqual(len(self.registry.list()), 2)
        self.assertTrue(all(row["status"] == "stopped" for row in self.registry.list()))

    def test_continuous_worker_uses_one_registration_across_jobs_and_idle(self):
        worker = self.load_worker()
        for key in ("a", "b"):
            self.store.enqueue({"scan_id": 1, "objects": [{"object_key": key}]})
        observed = []

        def observe():
            rows = self.registry.list()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["status"], "online")
            observed.append(rows[0]["worker_id"])

        def process(*args, **kwargs):
            observe()

        def idle(stop, seconds):
            observe()
            signal.raise_signal(signal.SIGTERM)

        args = ["--continuous", "--database", str(self.database),
                "--archive", str(self.database.parent)]
        with patch.object(worker, "run_bounded_object", side_effect=process), \
                patch.object(worker.StopFlag, "wait", autospec=True, side_effect=idle), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(worker.main(args), 0)
        self.assertEqual(len(observed), 3)
        self.assertEqual(len(set(observed)), 1)
        self.assertEqual(self.registry.list()[0]["status"], "stopped")
        self.assertEqual([self.store.get(i)["state"] for i in (1, 2)],
                         ["completed", "completed"])

    def test_heartbeat_failure_requests_checkpoint_shutdown(self):
        worker = self.load_worker()
        stop = worker.StopFlag()
        session = WorkerSession(self.store)
        stop.heartbeat = session
        self.assertFalse(stop.is_set())
        session._failure = RuntimeError("heartbeat failed")
        self.assertTrue(stop.is_set())

    def test_parallel_jobs_share_one_coordinator_registration(self):
        worker = self.load_worker()
        for key in ("a", "b"):
            self.store.enqueue({"scan_id": 1, "objects": [
                {"reset_date": "2026-01-01", "object_key": key}]})
        observed = []
        guard = threading.Lock()

        def process(*args, **kwargs):
            rows = self.registry.list()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["status"], "online")
            with guard:
                observed.append(rows[0]["worker_id"])

        def idle(stop, seconds):
            signal.raise_signal(signal.SIGTERM)

        args = ["--continuous", "--workers", "2", "--database", str(self.database),
                "--archive", str(self.database.parent)]
        with patch.object(worker, "run_bounded_object", side_effect=process), \
                patch.object(worker.StopFlag, "wait", autospec=True, side_effect=idle), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(worker.main(args), 0)
        self.assertEqual(len(observed), 2)
        self.assertEqual(len(set(observed)), 1)
        self.assertEqual(self.registry.list()[0]["status"], "stopped")
        self.assertEqual([self.store.get(i)["state"] for i in (1, 2)],
                         ["completed", "completed"])

    def test_health_wrapper_runs_with_active_registration(self):
        worker = self.load_worker()
        observed = []

        def health(callback):
            observed.append(self.registry.list()[0]["status"])
            result = callback()
            observed.append(self.registry.list()[0]["status"])
            return result

        args = ["--continuous", "--database", str(self.database),
                "--archive", str(self.database.parent)]
        with patch.object(worker, "run_with_health", side_effect=health) as wrapper, \
                patch.object(worker, "serve") as serve:
            self.assertEqual(worker.main(args), 0)
            wrapper.assert_called_once()
            serve.assert_called_once()
        self.assertEqual(observed, ["online", "online"])
        self.assertEqual(self.registry.list()[0]["status"], "stopped")

    def test_worker_heartbeat_does_not_extend_or_recover_job_leases(self):
        from tools.import_jobs import LeaseLost

        now = [1000]
        store = JobStore(self.database, lease_seconds=10, clock=lambda: now[0])
        job_id = store.enqueue({"scan_id": 1, "objects": [{"object_key": "a"}]})["id"]
        claimed, _ = store.claim()
        registry = WorkerRegistry(store)
        worker_id = registry.register()
        now[0] = 1011
        registry.pulse(worker_id)
        with store.connection() as db:
            row = db.execute("SELECT lease_token, lease_expires_at, state FROM import_jobs "
                             "WHERE id = ?", (job_id,)).fetchone()
        self.assertEqual(tuple(row), (claimed["lease_token"], 1010, "running"))
        self.assertEqual(registry.list()[0]["status"], "online")
        with self.assertRaises(LeaseLost):
            store.boundary(job_id, token=claimed["lease_token"], completed=True)
        self.assertEqual(store.recover_abandoned(), 1)
        self.assertEqual(store.get(job_id)["state"], "queued")
        self.assertEqual(store.get(job_id)["next_object"], 0)
        registry.stop(worker_id)
