"""Claim metrics, persisted checkpoints, and isolation regressions."""

import io
import json
from pathlib import Path
import tempfile
from threading import Barrier
import unittest
from unittest.mock import Mock, patch

from tools.import_jobs import JobStore, run_next, run_parallel, LeaseLost
from tools.job_metrics import JobMetrics, capture_child, record_received
from tools.job_resource_limits import ResourceLimits, run_bounded_object


class JobMetricsTest(unittest.TestCase):
    def test_rate_eta_and_resumed_cursor(self):
        now = [10.0]
        job = {"id": 1, "next_object": 2, "total_objects": 5, "state": "running"}
        metrics = JobMetrics(job, clock=lambda: now[0])
        self.assertIsNone(metrics.snapshot(job)["estimated_remaining_seconds"])
        now[0] += 4
        metrics.checkpoint({"size_bytes": 100})
        job["next_object"] = 3
        row = metrics.snapshot(job)
        self.assertEqual(row["objects_per_second"], 0.25)
        self.assertEqual(row["estimated_remaining_seconds"], 8)
        self.assertEqual(row["checkpointed_listed_bytes"], 100)
        self.assertIsNone(metrics.snapshot({**job, "state": "paused"})["estimated_remaining_seconds"])
        self.assertEqual(metrics.snapshot({**job, "state": "completed", "next_object": 5})
                         ["estimated_remaining_seconds"], 0)

    def test_persist_failure_and_resume_without_double_counting(self):
        with tempfile.TemporaryDirectory() as folder:
            store = JobStore(Path(folder) / "jobs.sqlite")
            self.assertIsNone(store.metrics(1))
            self.assertFalse(store.database.exists())
            job = store.enqueue({"scan_id": 1, "objects": [
                {"size_bytes": 10}, {"size_bytes": 20}]})["id"]
            self.assertIsNone(store.metrics(job))

            def pause(obj):
                record_received(15)
                store.control(job, "pause")

            self.assertEqual(run_next(store, pause)["state"], "paused")
            first = store.metrics(job)
            self.assertEqual((first["checkpointed_objects"], first["received_payload_bytes"]), (1, 15))
            self.assertEqual(first["checkpointed_listed_bytes"], 10)
            self.assertIsNone(first["estimated_remaining_seconds"])
            store.control(job, "resume")

            def fail(obj):
                record_received(7)
                raise OSError("private path")

            self.assertEqual(run_next(store, fail)["state"], "failed")
            last = JobStore(store.database).metrics(job)
            self.assertEqual(last["claim_start_object"], 1)
            self.assertEqual(last["checkpointed_objects"], 0)
            self.assertEqual(last["checkpointed_listed_bytes"], 0)
            self.assertEqual(last["received_payload_bytes"], 7)
            self.assertEqual(last["remaining_objects"], 1)
            self.assertIsNone(last["estimated_remaining_seconds"])
            self.assertGreaterEqual(last["thread_cpu_seconds"], 0)
            self.assertNotIn("private path", str(last))
            self.assertNotIn("lease_token", last)
            history = store.metrics_history(
                "2000-01-01T00:00:00+00:00", "2100-01-01T00:00:00+00:00"
            )
            self.assertEqual(len(history), 2)
            self.assertEqual(sum(row["received_payload_bytes"] for row in history), 22)
            self.assertEqual(len({row["claim_id"] for row in history}), 2)
            self.assertTrue(all(row["claim_started_at_utc"] for row in history))

    def test_parallel_claims_count_only_their_own_payload(self):
        with tempfile.TemporaryDirectory() as folder:
            store = JobStore(Path(folder) / "jobs.sqlite")
            ids = [store.enqueue({"scan_id": 1, "objects": [{"size_bytes": n}]})["id"]
                   for n in (10, 20)]
            gate = Barrier(2, timeout=5)

            def process(obj):
                record_received(obj["size_bytes"] * 2)
                gate.wait()

            record_received(999)
            run_parallel(store, process, 2)
            for job, size in zip(ids, (10, 20)):
                row = store.metrics(job)
                self.assertEqual(row["received_payload_bytes"], size * 2)
                self.assertEqual(row["checkpointed_listed_bytes"], size)
                self.assertEqual(row["estimated_remaining_seconds"], 0)

    def test_bounded_collector_reports_success_and_missing_measurements(self):
        stream = io.StringIO()
        with capture_child(stream):
            record_received(17)
        report = json.loads(stream.getvalue())
        self.assertEqual(report["received_payload_bytes"], 17)
        with tempfile.TemporaryDirectory() as folder:
            store = JobStore(Path(folder) / "jobs.sqlite")
            ids = [store.enqueue({"scan_id": 1, "objects": [{"size_bytes": 10}]})["id"]
                   for _ in range(2)]

            def bounded(job_id, token, obj, retry):
                child = Mock()
                child.returncode = 0 if job_id == ids[0] else 1
                child.communicate.return_value = (stream.getvalue() if job_id == ids[0] else "", None)
                process = Mock()
                process.__enter__ = Mock(return_value=child)
                process.__exit__ = Mock(return_value=False)
                with patch("subprocess.Popen", return_value=process):
                    run_bounded_object(store, job_id, token, Path(folder), obj, 10, 12,
                                       ResourceLimits())

            self.assertEqual(run_next(store, self.fail, job_processor=bounded)["state"], "completed")
            measured = store.metrics(ids[0])
            self.assertEqual(measured["received_payload_bytes"], 17)
            self.assertEqual((measured["child_attempts"], measured["child_reports"]), (1, 1))
            self.assertEqual(measured["child_cpu_seconds"], report["cpu_seconds"])
            self.assertEqual(run_next(store, self.fail, job_processor=bounded)["state"], "failed")
            missing = store.metrics(ids[1])
            self.assertEqual((missing["child_attempts"], missing["child_reports"]), (1, 0))
            self.assertIsNone(missing["received_payload_bytes"])
            self.assertIsNone(missing["child_cpu_seconds"])
            self.assertEqual(missing["checkpointed_objects"], 0)

    def test_expired_claim_cannot_overwrite_measurement(self):
        with tempfile.TemporaryDirectory() as folder:
            now = [100]
            store = JobStore(Path(folder) / "jobs.sqlite", lease_seconds=1, clock=lambda: now[0])
            job_id = store.enqueue({"scan_id": 1, "objects": [{}]})["id"]
            old, _ = store.claim()
            metric = JobMetrics(old)
            store.boundary(job_id, token=old["lease_token"], started=True, metrics=metric)
            first = store.metrics(job_id)
            now[0] += 2
            with self.assertRaises(LeaseLost):
                store.boundary(job_id, token=old["lease_token"], completed=True, metrics=metric)
            self.assertEqual(store.metrics(job_id), first)


if __name__ == "__main__":
    unittest.main()
