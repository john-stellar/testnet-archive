"""Persistent worker service and whole-object shutdown regression tests."""

import configparser
import fcntl
import importlib.util
from pathlib import Path
import sys
import signal
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from import_jobs import JobStore, run_next

SPEC = importlib.util.spec_from_file_location(
    "persistent_worker", ROOT / "tools/import-job-worker.py")
worker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(worker)


class WorkerServiceTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = JobStore(Path(directory.name) / "jobs.sqlite")
        self.stop = Event()

    def queue(self, *objects):
        return self.store.enqueue({"scan_id": 42, "objects": list(objects)})["id"]

    def test_continuous_drains_fifo_even_after_failed_job(self):
        ids = [self.queue("bad"), self.queue("a", "b"), self.queue("c")]
        seen, reports = [], []

        def process(obj):
            seen.append(obj)
            if obj == "bad":
                raise OSError("private details")

        def report(job):
            reports.append(job)
            if len(reports) == 3:
                self.stop.set()

        worker.serve(self.store, process, self.stop, 1, report)
        self.assertEqual(seen, ["bad", "a", "b", "c"])
        self.assertEqual([j["id"] for j in reports], ids)
        self.assertEqual([j["state"] for j in reports],
                         ["failed", "completed", "completed"])

    def test_idle_wait_accepts_later_work_and_stops(self):
        reports = []

        def wait(seconds):
            self.assertEqual(seconds, 7)
            if not reports:
                self.queue("later")
            else:
                self.stop.set()

        with patch.object(self.stop, "wait", side_effect=wait) as waiting:
            worker.serve(self.store, lambda obj: self.assertEqual(obj, "later"),
                         self.stop, 7, reports.append)
        self.assertEqual(waiting.call_count, 2)
        self.assertEqual([j["state"] for j in reports], ["completed"])

    def test_stop_checkpoints_then_restart_resumes(self):
        job = self.queue("first", "second")
        seen, reports = [], []

        def process(obj):
            seen.append(obj)
            self.stop.set()

        worker.serve(self.store, process, self.stop, 1, reports.append)
        self.assertEqual((reports[0]["state"], reports[0]["next_object"]), ("queued", 1))
        reopened = JobStore(self.store.database)
        self.assertEqual(run_next(reopened, seen.append)["state"], "completed")
        self.assertEqual(seen, ["first", "second"])
        self.assertEqual(reopened.get(job)["next_object"], 2)

    def test_shutdown_preserves_control_and_terminal_outcomes(self):
        for action, state in (("pause", "paused"), ("cancel", "canceled")):
            job = self.queue("first", "second")
            self.stop.clear()

            def process(obj):
                self.store.control(job, action)
                self.stop.set()

            result = run_next(self.store, process, stop_requested=self.stop.is_set)
            self.assertEqual((result["state"], result["next_object"]), (state, 1))
        self.stop.clear()
        job = self.queue("last")
        result = run_next(self.store, lambda obj: self.stop.set(),
                          stop_requested=self.stop.is_set)
        self.assertEqual((result["id"], result["state"]), (job, "completed"))
        self.stop.clear()
        job = self.queue("bad")

        def fail(obj):
            self.stop.set()
            raise OSError("failure")

        result = run_next(self.store, fail, stop_requested=self.stop.is_set)
        self.assertEqual((result["id"], result["state"]), (job, "failed"))

    def test_stop_before_claim_and_infrastructure_failure(self):
        job = self.queue("pending")
        self.stop.set()
        worker.serve(self.store, self.fail, self.stop, 1, self.fail)
        self.assertEqual(self.store.get(job)["state"], "queued")
        self.stop.clear()
        with patch.object(worker, "run_next", side_effect=OSError):
            with self.assertRaises(OSError):
                worker.serve(self.store, self.fail, self.stop, 1, self.fail)

    def test_stop_between_claim_and_first_object(self):
        job = self.queue("pending")
        # First two checks precede acquisition and claim; the third
        # occurs at the first object boundary.
        with patch.object(self.stop, "is_set", side_effect=[False, False, True]):
            result = run_next(self.store, self.fail, stop_requested=self.stop.is_set)
        self.assertEqual((result["id"], result["state"], result["next_object"]),
                         (job, "queued", 0))

    def test_archive_lock_coordinates_scheduled_work(self):
        root = self.store.database.parent / "archive"
        root.mkdir()

        def collect(path, obj, max_bytes, max_decoded_bytes):
            self.assertEqual(path, root)
            self.assertEqual(obj, "batch")
            with (root / ".scheduled.lock").open("a") as other:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)

        with patch.object(worker, "collect_object", side_effect=collect) as captured:
            worker.collect_locked(root, "batch", 1024, 1024)
            captured.assert_called_once_with(root, "batch", 1024, 1024)
        with (root / ".scheduled.lock").open("a") as other:
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_cli_installs_and_restores_signal_handlers(self):
        previous = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)}

        def serve(store, process, stop, interval, report):
            self.assertEqual(interval, 7)
            self.assertFalse(stop.is_set())
            signal.raise_signal(signal.SIGTERM)
            self.assertTrue(stop.is_set())
            stop.wait(300)  # Already stopped; must return immediately.

        with patch.object(worker, "serve", side_effect=serve) as captured:
            self.assertEqual(worker.main(["--continuous", "--poll-seconds", "7",
                                         "--database", str(self.store.database),
                                         "--archive", str(self.store.database.parent / "archive")]), 0)
            captured.assert_called_once()
        self.assertEqual({sig: signal.getsignal(sig) for sig in previous}, previous)

    def test_continuous_mode_invokes_health_wrapper(self):
        with patch.object(worker, "run_with_health", side_effect=lambda callback: callback()) as health:
            with patch.object(worker, "serve") as serve:
                self.assertEqual(worker.main(["--continuous", "--database", str(self.store.database),
                                             "--archive", str(self.store.database.parent / "archive")]), 0)
            health.assert_called_once()
            serve.assert_called_once()

    def test_service_config(self):
        cfg = configparser.ConfigParser(interpolation=None)
        cfg.read(ROOT / "deploy/systemd/testnet-archive-worker.service")
        service = cfg["Service"]
        self.assertEqual(service["Type"], "simple")
        self.assertEqual(service["Restart"], "on-failure")
        self.assertEqual(service["RestartSec"], "10s")
        self.assertEqual(service["TimeoutStopSec"], "5min")
        self.assertIn("--continuous --database %S/testnet-archive/import-jobs.sqlite",
                      service["ExecStart"])
        self.assertEqual(service["UMask"], "0077")
        self.assertEqual(cfg["Install"]["WantedBy"], "default.target")


if __name__ == "__main__":
    unittest.main()
