"""Exercise a service-style graceful interruption of a real bounded import."""

import json
import os
from pathlib import Path
import runpy
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from tests.test_bulk_download import archive, KEYS, PAYLOADS, RESET, Response
from import_jobs import JobStore

ROOT = Path(__file__).resolve().parents[2]
WORKER = ROOT / "tools/imports/job-worker.py"
CHILD = ROOT / "tools/job/resource_limits.py"
OBJECTS = [
    {"reset_date": RESET, "object_key": archive.PREFIX + RESET + "/" + key,
     "size_bytes": len(PAYLOADS[key]), "first_ledger": seq, "last_ledger": seq}
    for key, seq in zip(KEYS, (2, 3))
]


def fixture_child(root):
    """Replace only the upstream response boundary; no network access."""
    def request(url):
        path = urlsplit(url).path
        for key in KEYS:
            if path == "/" + archive.PREFIX + RESET + "/" + key:
                break
        else:
            raise AssertionError("Unexpected upstream object")
        # Exclusive creation also rejects duplicate upstream downloads.
        with (root / ("requested-" + key)).open("x"):
            pass
        if key == KEYS[0]:
            deadline = time.monotonic() + 20
            while not (root / "release").exists():
                if time.monotonic() >= deadline:
                    raise AssertionError("Fixture release timed out")
                time.sleep(0.02)
        return Response(PAYLOADS[key])

    with patch.object(archive, "request", request):
        runpy.run_path(str(CHILD), run_name="__main__")


def fixture_worker(root, args):
    """Launch the production CLI and its real child entry point with a fixture."""
    from job_resource_limits import subprocess as child_subprocess

    popen = child_subprocess.Popen

    def launch(command, **kwargs):
        if command != [sys.executable, str(CHILD)]:
            raise AssertionError("Unexpected collector command")
        return popen([sys.executable, "-m", "tests.worker.test_production_resume",
                      "child", str(root)], **kwargs)

    worker = runpy.run_path(str(WORKER))
    with patch.object(child_subprocess, "Popen", launch):
        return worker["main"](args)


@unittest.skipUnless(os.name == "posix", "requires POSIX worker signals")
class ProductionResumeTest(unittest.TestCase):
    def test_interrupt_bounded_worker_and_resume_same_job(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            store = JobStore(root / "jobs.sqlite")
            archive_root = root / "archive"
            job = store.enqueue({"scan_id": 42, "objects": OBJECTS})
            job_id = job["id"]
            command = [sys.executable, "-m", "tests.worker.test_production_resume",
                       "worker", str(root), "--database", str(store.database),
                       "--archive", str(archive_root), "--max-bytes", "1024",
                       "--max-decoded-bytes", "1024", "--job-runtime-seconds", "120"]
            first_marker = root / ("requested-" + KEYS[0])
            second_marker = root / ("requested-" + KEYS[1])

            # The supervisor's initial SIGTERM targets the main process, not
            # its collector child. A fresh session permits bounded cleanup
            # of only the test-owned processes if an assertion fails.
            with subprocess.Popen(command + ["--continuous", "--poll-seconds", "1"],
                                  cwd=ROOT, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True,
                                  start_new_session=True) as worker:
                try:
                    deadline = time.monotonic() + 20
                    while not first_marker.exists():
                        self.assertIsNone(worker.poll(), "Worker exited before collection")
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(0.02)
                    self.assertEqual(store.get(job_id)["state"], "running")
                    self.assertEqual(store.get(job_id)["next_object"], 0)
                    worker.send_signal(signal.SIGTERM)
                    (root / "release").touch()
                    out, err = worker.communicate(timeout=25)
                    self.assertEqual(worker.returncode, 0, out + err)
                finally:
                    if worker.poll() is None:
                        os.killpg(worker.pid, signal.SIGKILL)
                        worker.communicate(timeout=5)

            stopped = store.get(job_id)
            self.assertEqual((stopped["state"], stopped["next_object"]), ("queued", 1))
            self.assertFalse(second_marker.exists())
            first = archive_root / archive.backup_path(RESET, KEYS[0])
            original = {p.name: p.read_bytes() for p in first.iterdir()}
            self.assertEqual(original[KEYS[0]], PAYLOADS[KEYS[0]])

            def resources():
                with store.connection() as db:
                    row = db.execute(
                        "SELECT resource_started_at, resource_network_bytes, resource_disk_bytes "
                        "FROM import_jobs WHERE id = ?", (job_id,)).fetchone()
                    return tuple(row)

            before = resources()
            self.assertIsNotNone(before[0])
            self.assertEqual(before[1], len(PAYLOADS[KEYS[0]]))
            self.assertEqual(before[2], before[1] + archive.MAX_MANIFEST_BYTES)

            resumed = subprocess.run(command, cwd=ROOT, capture_output=True,
                                     text=True, timeout=40)
            self.assertEqual(resumed.returncode, 0, resumed.stdout + resumed.stderr)
            self.assertEqual(json.loads(resumed.stdout)["id"], job_id)
            finished = store.get(job_id)
            self.assertEqual((finished["state"], finished["next_object"],
                              finished["total_objects"]), ("completed", 2, 2))
            self.assertEqual(len(store.list()), 1)
            self.assertTrue(second_marker.exists())
            self.assertEqual({p.name: p.read_bytes() for p in first.iterdir()}, original)
            self.assertEqual(resources(), (
                before[0], sum(map(len, PAYLOADS.values())),
                sum(map(len, PAYLOADS.values())) + 2 * archive.MAX_MANIFEST_BYTES))
            audit = archive.audit(archive_root)
            self.assertEqual(audit["failed"], 0)
            self.assertEqual(len(audit["results"]), 2)


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] in ("child", "worker"):
        if sys.argv[1] == "child":
            fixture_child(Path(sys.argv[2]))
        else:
            raise SystemExit(fixture_worker(Path(sys.argv[2]), sys.argv[3:]))
    else:
        unittest.main()
