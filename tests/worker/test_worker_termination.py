"""Abrupt worker termination and restart at real collector/queue boundaries.

Use a separate interpreter and os._exit to leave locks, staging files and
uncommitted SQLite transactions exactly as a killed worker would. Fixtures
are local, and a deterministic clock avoids sleeping for lease expiration.
"""

from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tests.test_bulk_download import archive, KEYS, PAYLOADS, RESET, Response, Source
from collection_ingestion import collect_object
from import_jobs import JobStore, LeaseLost, run_next


EXIT_CODE = 73
NOW = 1000
LEASE = 30
OBJECTS = [
    {"reset_date": RESET, "object_key": archive.PREFIX + RESET + "/" + key,
     "size_bytes": len(PAYLOADS[key]), "first_ledger": seq, "last_ledger": seq}
    for key, seq in zip(KEYS, (2, 3))
]


def terminate():
    os._exit(EXIT_CODE)


def crashed_worker(root, stage):
    store = JobStore(root / "jobs.sqlite", lease_seconds=LEASE, clock=lambda: NOW)
    source = Source()
    first = root / "archive" / archive.backup_path(RESET, KEYS[0])
    original_claim = store.claim
    original_boundary = store.boundary
    original_connection = store.connection
    original_validate = archive.validate_payload
    original_sync_file = archive.sync_file
    original_sync_directory = archive.sync_directory
    original_rename = Path.rename

    def claim(**kwargs):
        if stage == "before-claim":
            terminate()
        result = original_claim(**kwargs)
        if stage == "after-claim":
            terminate()
        return result

    def boundary(job_id, **kwargs):
        completed = kwargs.get("completed", False)
        if completed and stage == "during-checkpoint":
            # Exit after the UPDATE but before the real connection commits.
            @contextmanager
            def connection(*, write=False):
                with original_connection(write=write) as db:
                    yield db
                    terminate()

            with patch.object(store, "connection", connection):
                return original_boundary(job_id, **kwargs)
        result = original_boundary(job_id, **kwargs)
        if kwargs.get("started") and stage == "after-attempt-marker":
            terminate()
        if completed and stage == "after-checkpoint" and result["next_object"] == 1:
            terminate()
        if completed and stage == "after-final-checkpoint" and result["state"] == "completed":
            terminate()
        return result

    class InterruptedResponse(Response):
        def read(self, size=-1):
            if self.tell():
                terminate()
            return super().read(1)

    def opener(url):
        if stage == "during-download":
            return InterruptedResponse(PAYLOADS[KEYS[0]])
        return source(url)

    def validate(*args, **kwargs):
        if stage == "before-validation":
            terminate()
        result = original_validate(*args, **kwargs)
        if stage == "after-validation":
            terminate()
        return result

    def sync_file(destination):
        original_sync_file(destination)
        if stage == "after-manifest" and str(destination.name).endswith(".backref.json"):
            terminate()

    def sync_directory(path):
        original_sync_directory(path)
        if stage == "before-publication" and ".partial-" in path.name:
            terminate()

    def rename(path, target):
        result = original_rename(path, target)
        if stage == "after-publication" and target == first:
            terminate()
        return result

    def process(obj):
        collect_object(root / "archive", obj, 1024, 1024, opener=opener)
        if stage == "before-checkpoint":
            terminate()

    with ExitStack() as stack:
        for owner, name, replacement in (
            (store, "claim", claim),
            (store, "boundary", boundary),
            (archive, "validate_payload", validate),
            (archive, "sync_file", sync_file),
            (archive, "sync_directory", sync_directory),
            (Path, "rename", rename),
        ):
            stack.enter_context(patch.object(owner, name, replacement))
        run_next(store, process)
    raise AssertionError("Worker did not reach the requested termination point")


class WorkerTerminationTest(unittest.TestCase):
    def test_abrupt_termination_at_processing_stages(self):
        # Expected durable cursor, published first object, abandoned reservation.
        cases = (
            ("before-claim", 0, False, False),
            ("after-claim", 0, False, False),
            ("after-attempt-marker", 0, False, False),
            ("during-download", 0, False, True),
            ("before-validation", 0, False, True),
            ("after-validation", 0, False, True),
            ("after-manifest", 0, False, True),
            ("before-publication", 0, False, True),
            ("after-publication", 0, True, True),
            ("before-checkpoint", 0, True, False),
            ("during-checkpoint", 0, True, False),
            ("after-checkpoint", 1, True, False),
            ("after-final-checkpoint", 2, True, False),
        )
        for stage, cursor, published, reserved in cases:
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as directory:
                self.check_restart(Path(directory), stage, cursor, published, reserved)

    def check_restart(self, root, stage, cursor, published, reserved):
        database = root / "jobs.sqlite"
        archive_root = root / "archive"
        store = JobStore(database, lease_seconds=LEASE, clock=lambda: NOW)
        job_id = store.enqueue({"scan_id": 42, "objects": OBJECTS})["id"]
        child = subprocess.run(
            [sys.executable, "-m", "tests.worker.test_worker_termination", str(root), stage],
            capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(child.returncode, EXIT_CODE, child.stdout + child.stderr)
        job = store.get(job_id)
        expected_state = ("queued" if stage == "before-claim" else
                          "completed" if cursor == 2 else "running")
        self.assertEqual((job["state"], job["next_object"]), (expected_state, cursor))
        with store.connection() as db:
            row = db.execute("SELECT lease_token, object_started FROM import_jobs WHERE id = ?",
                             (job_id,)).fetchone()
            token = row["lease_token"]
            self.assertEqual(bool(row["object_started"]),
                             stage not in ("before-claim", "after-claim",
                                           "after-checkpoint", "after-final-checkpoint"))
        first = archive_root / archive.backup_path(RESET, KEYS[0])
        reservation = first.parent / ("." + KEYS[0] + ".lock")
        partials = list(first.parent.glob("." + KEYS[0] + ".partial-*"))
        self.assertEqual(first.exists(), published)
        self.assertEqual(reservation.is_dir(), reserved)
        self.assertEqual(len(partials), int(reserved and not published))
        original = None
        if published:
            original = {p.name: p.read_bytes() for p in first.iterdir()}
            self.assertEqual(original[KEYS[0]], PAYLOADS[KEYS[0]])
        if archive_root.exists():
            audit = archive.audit(archive_root)
            self.assertEqual(audit["failed"], 0)
            self.assertEqual(len(audit["results"]), 2 if cursor == 2 else int(published))

        source = Source()

        def collect(obj, reuse=False):
            return collect_object(archive_root, obj, 1024, 1024,
                                  opener=source, reuse_existing=reuse)

        # A live lease is not stolen, even though the child already exited.
        if expected_state == "running":
            self.assertIsNone(run_next(store, self.fail))
        self.assertEqual(store.recover_abandoned(), 0)
        reopened = JobStore(database, lease_seconds=LEASE, clock=lambda: NOW + LEASE)
        self.assertEqual(reopened.recover_abandoned(), int(expected_state == "running"))
        self.assertEqual(reopened.get(job_id)["next_object"], cursor)
        if token is not None:
            with self.assertRaises(LeaseLost):
                reopened.boundary(job_id, token=token, completed=True)

        if reserved and not published:
            # The existing recovery contract fails closed on orphaned reservations.
            # Only the fixture's known abandoned files are removed, after child exit.
            with self.assertRaises(FileExistsError):
                collect(OBJECTS[0], True)
            self.assertEqual(source.requests, [])
            self.assertFalse(first.exists())
            for partial in partials:
                shutil.rmtree(partial)
            reservation.rmdir()

        result = run_next(reopened, collect, resume_object=lambda obj: collect(obj, True))
        if cursor == 2:
            self.assertIsNone(result)
        else:
            self.assertEqual((result["state"], result["next_object"]), ("completed", 2))
        self.assertEqual(reopened.get(job_id)["state"], "completed")
        self.assertEqual(source.requests, [(RESET, key) for key in
                                           KEYS[2 if cursor == 2 else int(published):]])
        if original is not None:
            self.assertEqual({p.name: p.read_bytes() for p in first.iterdir()}, original)
        if reserved and published:
            self.assertTrue(reservation.is_dir())
        audit = archive.audit(archive_root)
        self.assertEqual(audit["failed"], 0)
        self.assertEqual(len(audit["results"]), 2)
        self.assertIsNone(run_next(reopened, self.fail))


if __name__ == "__main__":
    if len(sys.argv) == 3:
        crashed_worker(Path(sys.argv[1]), sys.argv[2])
    else:
        unittest.main()
