"""Per-job resource limits must survive recovery and isolate worker failures."""

from pathlib import Path
import resource
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from import_jobs import JobStore, run_next, run_parallel
from job_resource_limits import ResourceLimits, bounded_opener, run_bounded_object, set_memory_limit
from testnet_archive import MAX_MANIFEST_BYTES


class JobResourceLimitsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.now = 100
        self.store = JobStore(self.root / "jobs.sqlite", lease_seconds=10,
                              clock=lambda: self.now)

    def claim(self):
        self.store.enqueue({"scan_id": 1, "objects": ["batch"]})
        return self.store.claim()[0]

    def test_limits_validate(self):
        for value in (0, -1, True, 2**63):
            with self.assertRaises(ValueError):
                ResourceLimits(memory_bytes=value)

    def test_reservations_persist_and_are_atomic(self):
        job = self.claim()
        args = job["id"], job["lease_token"]
        self.store.reserve_resources(*args, 4, 6, 10, 10)
        with self.assertRaises(ValueError):
            self.store.reserve_resources(*args, 1, 5, 10, 10)
        self.store.reserve_resources(*args, 6, 4, 10, 10)
        self.now += 11
        self.store = JobStore(self.store.database, clock=lambda: self.now)
        recovered = self.store.claim()[0]
        self.assertEqual(recovered["id"], job["id"])
        with self.assertRaises(ValueError):
            self.store.reserve_resources(recovered["id"], recovered["lease_token"], 1, 0, 10, 10)

    def test_runtime_not_reset_by_recovery(self):
        job = self.claim()
        self.assertEqual(self.store.resource_time_remaining(job["id"], job["lease_token"], 20), 20)
        self.now += 11
        job = self.store.claim()[0]
        self.assertEqual(self.store.resource_time_remaining(job["id"], job["lease_token"], 20), 9)

    def test_response_reservation_precedes_payload_and_counts_retries(self):
        job = self.claim()
        response = Mock(status=200, headers={"Content-Length": "5"})
        limits = ResourceLimits(network_bytes=10, disk_bytes=2 * (5 + MAX_MANIFEST_BYTES))
        opener = bounded_opener(self.store, job["id"], job["lease_token"], limits, 10,
                                Mock(return_value=response))
        self.assertIs(opener("url"), response)
        self.assertIs(opener("url"), response)
        with self.assertRaises(ValueError):
            opener("url")
        response.read.assert_not_called()
        response.close.assert_called_once()

    def test_ambiguous_transfer_framing_is_rejected(self):
        job = self.claim()
        response = Mock(status=200, headers={"Content-Length": "5",
                                             "Transfer-Encoding": "chunked"})
        opener = bounded_opener(self.store, job["id"], job["lease_token"],
                                ResourceLimits(), 10, Mock(return_value=response))
        with self.assertRaises(ValueError):
            opener("url")
        response.read.assert_not_called()
        response.close.assert_called_once()

    def test_disk_limit_independently_rejects_response(self):
        job = self.claim()
        response = Mock(status=200, headers={"Content-Length": "5"})
        opener = bounded_opener(self.store, job["id"], job["lease_token"],
                                ResourceLimits(disk_bytes=MAX_MANIFEST_BYTES + 4),
                                10, Mock(return_value=response))
        with self.assertRaises(ValueError):
            opener("url")
        response.close.assert_called_once()

    def test_memory_limit_never_raises_inherited_ceiling(self):
        with patch("resource.getrlimit", return_value=(100, 200)), patch("resource.setrlimit") as set_limit:
            set_memory_limit(300)
        set_limit.assert_called_once_with(resource.RLIMIT_AS, (100, 100))

    def test_timeout_terminates_child_and_does_not_advance_job(self):
        job = self.store.enqueue({"scan_id": 1, "objects": ["batch"]})
        child = Mock()
        child.communicate.side_effect = [subprocess.TimeoutExpired("child", 1), None]
        process = Mock()
        process.__enter__ = Mock(return_value=child)
        process.__exit__ = Mock(return_value=False)

        def bounded(job_id, token, obj, retry):
            run_bounded_object(self.store, job_id, token, self.root, obj, 10, 12,
                               ResourceLimits(runtime_seconds=1))

        with patch("subprocess.Popen", return_value=process):
            result = run_next(self.store, self.fail, job_processor=bounded)
        self.assertEqual((result["id"], result["state"], result["next_object"]),
                         (job["id"], "failed", 0))
        child.terminate.assert_called_once()

    def test_parallel_budget_failure_does_not_affect_another_job(self):
        first = self.store.enqueue({"scan_id": 1, "objects": ["too-big"]})
        second = self.store.enqueue({"scan_id": 1, "objects": ["small"]})

        def bounded(job_id, token, obj, retry):
            self.store.reserve_resources(job_id, token, 2 if obj == "too-big" else 1,
                                         1, 1, 1)

        results = run_parallel(self.store, self.fail, 2, job_processor=bounded)
        self.assertEqual([(j["id"], j["state"], j["next_object"]) for j in results],
                         [(first["id"], "failed", 0), (second["id"], "completed", 1)])


if __name__ == "__main__":
    unittest.main()
