"""Structured worker processing logs and durable checkpoint ordering."""

from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch

from tools.import_jobs import JobStore, LeaseLost, run_next, run_parallel


LOGGER = "testnet_archive.processing"
OBJECT = {"reset_date": "2026-01-01", "first_ledger": 2, "last_ledger": 9,
          "size_bytes": 128, "object_key": "private-key\nforged-event"}


class ProcessingLogsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.now = 1000
        self.store = JobStore(Path(directory.name) / "jobs.sqlite", lease_seconds=30,
                              clock=lambda: self.now)

    def queue(self, *objects):
        return self.store.enqueue({"scan_id": 42, "objects": list(objects)})["id"]

    def records(self, captured):
        records = [json.loads(record.getMessage()) for record in captured.records]
        for record in records:
            self.assertEqual(record["schema"], "testnet-archive.processing.v1")
            self.assertEqual(datetime.fromisoformat(record["timestamp"]).tzinfo, timezone.utc)
            self.assertEqual(record["scan_id"], 42)
            self.assertNotIn("lease_token", record)
            self.assertNotIn("object_key", record)
            self.assertNotIn("private-key", json.dumps(record))
            self.assertNotIn("forged-event", json.dumps(record))
            if "duration_ms" in record:
                self.assertGreaterEqual(record["duration_ms"], 0)
        return records

    def test_success_and_failure_are_correlated_with_durable_cursor(self):
        job_id = self.queue(OBJECT, OBJECT)
        calls = []

        def process(obj):
            calls.append(obj)
            if len(calls) == 2:
                raise OSError("private-url and credential")

        with self.assertLogs(LOGGER, level="INFO") as captured:
            result = run_next(self.store, process)
        rows = self.records(captured)
        self.assertEqual([r["event"] for r in rows], [
            "job_claimed", "object_started", "object_checkpointed",
            "object_started", "object_failed", "job_finished"])
        self.assertEqual([r["next_object"] for r in rows], [0, 0, 1, 1, 1, 1])
        self.assertEqual({r["job_id"] for r in rows}, {job_id})
        self.assertEqual(len({r["attempt_id"] for r in rows}), 1)
        self.assertEqual(rows[1]["reset_date"], "2026-01-01")
        self.assertEqual(rows[1]["first_ledger"], 2)
        self.assertEqual(rows[1]["last_ledger"], 9)
        self.assertEqual(rows[1]["size_bytes"], 128)
        self.assertEqual(rows[2]["object_index"], 0)
        self.assertEqual(rows[4]["object_index"], 1)
        self.assertEqual(rows[4]["error_kind"], "os_error")
        self.assertEqual(rows[4]["level"], "warning")
        self.assertNotIn("private-url", str(captured.output))
        self.assertEqual(rows[-1]["state"], "failed")
        self.assertEqual(result, self.store.get(job_id))

    def test_interrupted_checkpoint_and_recovery_have_distinct_attempts(self):
        job_id = self.queue(OBJECT)
        original = self.store.boundary

        def lose_checkpoint(*args, **kwargs):
            if kwargs.get("completed"):
                raise LeaseLost("private lease credential")
            return original(*args, **kwargs)

        with self.assertLogs(LOGGER, level="INFO") as captured:
            with patch.object(self.store, "boundary", side_effect=lose_checkpoint):
                with self.assertRaises(LeaseLost):
                    run_next(self.store, lambda obj: None)
            self.now += 30
            result = run_next(self.store, self.fail, resume_object=lambda obj: None)
        rows = self.records(captured)
        self.assertEqual([r["event"] for r in rows], [
            "job_claimed", "object_started", "job_interrupted",
            "job_claimed", "object_started", "object_checkpointed", "job_finished"])
        self.assertEqual(rows[2]["next_object"], 0)
        self.assertEqual(rows[2]["error_kind"], "lease_lost")
        self.assertNotEqual(rows[0]["attempt_id"], rows[3]["attempt_id"])
        self.assertTrue(rows[4]["retry"])
        self.assertEqual(result["state"], "completed")
        self.assertEqual(self.store.get(job_id)["next_object"], 1)

    def test_parallel_attempts_are_distinct(self):
        ids = [self.queue(OBJECT, OBJECT) for _ in range(2)]
        barrier = Barrier(2, timeout=5)

        with self.assertLogs(LOGGER, level="INFO") as captured:
            results = run_parallel(self.store, lambda obj: barrier.wait(), 2)
        rows = self.records(captured)
        for job_id in ids:
            events = [r for r in rows if r["job_id"] == job_id]
            self.assertEqual([r["event"] for r in events], [
                "job_claimed", "object_started", "object_checkpointed",
                "object_started", "object_checkpointed", "job_finished"])
            self.assertEqual(len({r["attempt_id"] for r in events}), 1)
            self.assertEqual(events[-1]["state"], "completed")
        self.assertEqual(len({r["attempt_id"] for r in rows}), 2)
        self.assertEqual([r["state"] for r in results], ["completed", "completed"])

    def test_paused_at_boundary_and_malformed_metadata(self):
        job_id = self.queue({"reset_date": "private\ntext", "size_bytes": True}, OBJECT)
        with self.assertLogs(LOGGER, level="INFO") as captured:
            result = run_next(self.store, lambda obj: self.store.control(job_id, "pause"))
        rows = self.records(captured)
        self.assertNotIn("reset_date", rows[1])
        self.assertNotIn("size_bytes", rows[1])
        self.assertEqual(rows[-1]["state"], "paused")
        self.assertEqual(result["next_object"], 1)


if __name__ == "__main__":
    unittest.main()
