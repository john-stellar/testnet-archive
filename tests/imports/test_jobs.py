"""Regression tests for persistent import lifecycle and authorized controls."""

import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from wsgiref.util import setup_testing_defaults

from tools.import_jobs import JobStore, JOBS_ENV, JOBS_ROUTE, LeaseLost, run_next
from tools.admin_auth import create_app, ACCOUNTS_ENV, DIGEST_ENV, AUDIT_ENV


PLAN = {"scan_id": 42, "objects": [{"object_key": "a"}, {"object_key": "b"}]}


class ImportJobsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.now = 1000
        self.store = JobStore(self.root / "jobs.sqlite", lease_seconds=30, clock=lambda: self.now)
        self.token = "ab" * 32
        self.settings = {
            DIGEST_ENV: hashlib.sha256(self.token.encode()).hexdigest(),
            ACCOUNTS_ENV: "administrator",
            AUDIT_ENV: self.root / "audit.sqlite",
            JOBS_ENV: self.store.database,
        }

    def enqueue(self):
        return self.store.enqueue(PLAN)["id"]

    def test_fifo_pause_resume_cancel_and_persistence(self):
        first, second = self.enqueue(), self.enqueue()
        self.store.control(first, "pause")
        self.store.control(second, "cancel")
        self.assertIsNone(run_next(self.store, self.fail))
        self.store.control(first, "resume")
        seen = []

        def process(obj):
            seen.append(obj)
            self.store.control(first, "pause")

        self.assertEqual(run_next(self.store, process)["state"], "paused")
        reopened = JobStore(self.store.database)
        self.assertEqual(reopened.get(first)["next_object"], 1)
        reopened.control(first, "resume")
        self.assertEqual(run_next(reopened, seen.append)["state"], "completed")
        self.assertEqual(seen, PLAN["objects"])
        with reopened.connection() as db:
            attempts = db.execute(
                "SELECT retry, outcome FROM import_job_attempts ORDER BY id"
            ).fetchall()
        self.assertEqual([(row["retry"], row["outcome"]) for row in attempts],
                         [(0, "succeeded"), (0, "succeeded")])
        self.assertEqual(reopened.get(second)["state"], "canceled")
        with self.assertRaises(ValueError):
            reopened.control(second, "resume")

    def test_running_cancel_stops_at_batch_boundary(self):
        job = self.enqueue()
        seen = []

        def process(obj):
            seen.append(obj)
            self.assertEqual(self.store.control(job, "cancel")["state"], "canceling")

        result = run_next(self.store, process)
        self.assertEqual((result["state"], result["next_object"]), ("canceled", 1))
        self.assertEqual(seen, PLAN["objects"][:1])
        self.assertIsNone(run_next(self.store, self.fail))

    def test_failure_and_interruption(self):
        job = self.enqueue()

        def interrupt(obj):
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            run_next(self.store, interrupt)
        self.assertEqual(self.store.get(job)["state"], "running")

        def fail(obj):
            raise OSError("private path")

        self.assertIsNone(run_next(self.store, self.fail))
        self.now += 30
        result = run_next(self.store, fail)
        self.assertEqual((result["state"], result["next_object"]), ("failed", 0))
        with self.store.connection() as db:
            attempts = db.execute(
                "SELECT retry, outcome FROM import_job_attempts ORDER BY id"
            ).fetchall()
        self.assertEqual([(row["retry"], row["outcome"]) for row in attempts],
                         [(0, "interrupted"), (1, "failed")])
        self.assertIsNone(run_next(self.store, self.fail))

    def test_expiration_recovers_checkpoint_and_fences_old_worker(self):
        job_id = self.enqueue()
        job, _ = self.store.claim()
        old = job["lease_token"]
        self.assertNotIn("lease_token", self.store.get(job_id))
        self.store.boundary(job_id, token=old, completed=True)
        self.now += 20
        self.store.renew(job_id, old)
        self.now += 10
        self.assertIsNone(self.store.claim())
        self.assertEqual(self.store.recover_abandoned(), 0)
        self.now += 20
        with self.assertRaises(LeaseLost):
            self.store.renew(job_id, old)
        with self.assertRaises(LeaseLost):
            self.store.boundary(job_id, token=old, completed=True)
        recovered, _ = self.store.claim()
        self.assertEqual(recovered["next_object"], 1)
        self.assertNotEqual(recovered["lease_token"], old)
        with self.assertRaises(LeaseLost):
            self.store.boundary(job_id, token=old, failed=True)
        result = self.store.boundary(job_id, token=recovered["lease_token"], completed=True)
        self.assertEqual((result["state"], result["next_object"]), ("completed", 2))
        self.assertEqual(self.store.recover_abandoned(), 0)

    def test_abandoned_control_requests_are_resolved(self):
        for action, terminal in (("pause", "paused"), ("cancel", "canceled")):
            job_id = self.enqueue()
            claimed, _ = self.store.claim()
            self.store.boundary(job_id, token=claimed["lease_token"], completed=True)
            self.store.control(job_id, action)
            self.assertEqual(self.store.recover_abandoned(), 0)
            self.now += 30
            self.assertEqual(self.store.recover_abandoned(), 1)
            job = self.store.get(job_id)
            self.assertEqual((job["state"], job["next_object"]), (terminal, 1))
            with self.assertRaises(LeaseLost):
                self.store.boundary(job_id, token=claimed["lease_token"])

    def test_parallel_claims_have_independent_leases(self):
        first_id, second_id = self.enqueue(), self.enqueue()
        first, _ = self.store.claim()
        second, _ = self.store.claim(recover=False)
        self.assertEqual((first["id"], second["id"]), (first_id, second_id))
        self.assertNotEqual(first["lease_token"], second["lease_token"])
        self.now += 20
        self.store.renew(second_id, second["lease_token"])
        self.now += 10
        self.assertEqual(self.store.recover_abandoned(), 1)
        self.assertEqual(self.store.get(first_id)["state"], "queued")
        self.assertEqual(self.store.get(second_id)["state"], "running")
        with self.assertRaises(LeaseLost):
            self.store.boundary(first_id, token=first["lease_token"], completed=True)
        self.store.boundary(second_id, token=second["lease_token"], completed=True)
        self.assertEqual(self.store.get(second_id)["next_object"], 1)

    def test_requeue_releases_lease_immediately(self):
        job_id = self.enqueue()
        job, _ = self.store.claim()
        old = job["lease_token"]
        result = self.store.boundary(job_id, token=old, completed=True, requeue=True)
        self.assertEqual((result["state"], result["next_object"]), ("queued", 1))
        with self.assertRaises(LeaseLost):
            self.store.renew(job_id, old)
        seen = []
        self.assertEqual(run_next(self.store, seen.append)["state"], "completed")
        self.assertEqual(seen, PLAN["objects"][1:])

    def test_legacy_active_job_is_recovered_without_losing_cursor(self):
        import sqlite3

        with sqlite3.connect(self.store.database) as db:
            db.execute("""CREATE TABLE import_jobs (
                id INTEGER PRIMARY KEY, scan_id INTEGER NOT NULL,
                objects TEXT NOT NULL, total_objects INTEGER NOT NULL,
                next_object INTEGER NOT NULL, state TEXT NOT NULL)""")
            db.execute("INSERT INTO import_jobs VALUES (1, 42, ?, 2, 1, 'running')",
                       (json.dumps(PLAN["objects"]),))
        self.assertEqual(self.store.get(1)["next_object"], 1)
        seen = []
        self.assertEqual(run_next(self.store, seen.append)["state"], "completed")
        self.assertEqual(seen, PLAN["objects"][1:])

    def test_worker_renews_during_object_processing(self):
        import threading

        store = JobStore(self.store.database, lease_seconds=3)
        store.enqueue({"scan_id": 42, "objects": PLAN["objects"][:1]})
        renewed = threading.Event()
        original = store.renew

        def renew(job_id, token):
            original(job_id, token)
            renewed.set()

        with patch.object(store, "renew", side_effect=renew):
            def process(obj):
                self.assertTrue(renewed.wait(2.5))
            self.assertEqual(run_next(store, process)["state"], "completed")

    def request(self, method, path=JOBS_ROUTE, body=None, authorized=True, **headers):
        env = {}
        setup_testing_defaults(env)
        raw = b"" if body is None else json.dumps(body).encode()
        env.update(PATH_INFO=path, REQUEST_METHOD=method, CONTENT_LENGTH=str(len(raw)),
                   CONTENT_TYPE="application/json", **{"wsgi.url_scheme": "https",
                   "wsgi.input": io.BytesIO(raw)})
        if authorized:
            env["HTTP_AUTHORIZATION"] = "Bearer " + self.token
        env.update(headers)
        response = {}

        def start(status, headers, exc_info=None):
            response["status"] = status
            response["headers"] = dict(headers)

        response["body"] = json.loads(b"".join(create_app(self.settings)(env, start)))
        return response

    def test_api_authorization_and_server_resolved_selection(self):
        selection = {"scan_id": 42, "ranges": []}
        with patch("tools.admin_auth.resolve_request", return_value=("200 OK", PLAN)) as resolve:
            self.assertEqual(self.request("POST", body=selection, authorized=False)["status"], "401 Unauthorized")
            resolve.assert_not_called()
            self.assertFalse(self.store.database.exists())
            self.assertEqual(self.request("GET")["body"], {"jobs": []})
            self.assertFalse(self.store.database.exists())
            self.assertEqual(self.request("POST", body={**selection, "scan_id": 41})["status"], "409 Conflict")
            response = self.request("POST", body=selection)
            self.assertEqual(response["status"], "201 Created")
            job = response["body"]["id"]
            path = JOBS_ROUTE + "/" + str(job)
            self.assertEqual(self.request("GET", path + "/pause")["status"], "405 Method Not Allowed")
            self.assertEqual(self.request("POST", path + "/pause")["body"]["state"], "paused")
            self.assertEqual(self.request("POST", path + "/resume")["body"]["state"], "queued")
            self.assertEqual(self.request("POST", path + "/cancel")["body"]["state"], "canceled")
            self.assertEqual(self.request("POST", path + "/resume")["status"], "409 Conflict")
            self.assertEqual(self.request("GET", path)["body"]["state"], "canceled")
            self.assertEqual(self.request("GET")["headers"]["Cache-Control"], "no-store")

    def test_budget_rejection_does_not_queue(self):
        from tools.import_budget import STORAGE_LIMIT, STORAGE_RATE

        self.settings.update({STORAGE_LIMIT: "0.00", STORAGE_RATE: "1"})
        plan = {"scan_id": 42, "objects": [{"size_bytes": 100}], "missing_ranges": []}
        with patch("tools.admin_auth.resolve_request", return_value=("200 OK", plan)):
            response = self.request("POST", body={"scan_id": 42, "ranges": []})
        self.assertEqual(response["status"], "422 Unprocessable Entity")
        self.assertFalse(self.store.database.exists())

    def test_competing_worker_cannot_claim_same_database(self):
        self.enqueue()

        def process(obj):
            with self.assertRaises(BlockingIOError):
                run_next(self.store, self.fail)

        self.assertEqual(run_next(self.store, process)["state"], "completed")

    def test_recovery_reuses_published_object_before_cursor_commit(self):
        from tests.test_bulk_download import Source, RESET, KEYS, PAYLOADS, archive
        from collection_ingestion import collect_object

        source = Source()
        root = self.root / "archive"
        objects = [{"reset_date": RESET, "object_key": archive.PREFIX + RESET + "/" + key,
                    "size_bytes": len(PAYLOADS[key]), "first_ledger": seq, "last_ledger": seq}
                   for key, seq in zip(KEYS, (2, 3))]
        job_id = self.store.enqueue({"scan_id": 42, "objects": objects})["id"]

        def collect(obj):
            collect_object(root, obj, 1024, 1024, opener=source)

        def interrupt(obj):
            collect(obj)
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            run_next(self.store, interrupt)
        self.assertEqual(self.store.get(job_id)["next_object"], 0)
        folder = root / archive.backup_path(RESET, KEYS[0])
        reservation = folder.parent / ("." + KEYS[0] + ".lock")
        reservation.mkdir()
        manifest = folder / (KEYS[0] + ".backref.json")
        original = manifest.read_bytes()

        def resume(obj):
            collect_object(root, obj, 1024, 1024, opener=source, reuse_existing=True)

        self.now += 30
        reopened = JobStore(self.store.database, clock=lambda: self.now)
        result = run_next(reopened, collect, resume_object=resume)
        self.assertEqual((result["state"], result["next_object"]), ("completed", 2))
        self.assertEqual(source.requests, [(RESET, key) for key in KEYS])
        self.assertEqual(manifest.read_bytes(), original)
        self.assertTrue(reservation.is_dir())

    def test_recovery_rejects_corruption_and_downloads_unpublished_objects(self):
        from tests.test_bulk_download import Source, RESET, KEYS, PAYLOADS, archive
        from collection_ingestion import collect_object

        for published in (False, True):
            with self.subTest(published=published):
                source = Source()
                root = self.root / str(published)
                key = KEYS[0]
                obj = {"reset_date": RESET, "object_key": archive.PREFIX + RESET + "/" + key,
                       "size_bytes": len(PAYLOADS[key]), "first_ledger": 2, "last_ledger": 2}
                job_id = self.store.enqueue({"scan_id": 42, "objects": [obj]})["id"]

                def interrupt(batch):
                    if published:
                        collect_object(root, batch, 1024, 1024, opener=source)
                    raise KeyboardInterrupt

                with self.assertRaises(KeyboardInterrupt):
                    run_next(self.store, interrupt)
                if published:
                    artifact = root / archive.backup_path(RESET, key) / key
                    artifact.write_bytes(b"x" * artifact.stat().st_size)
                source.requests.clear()
                self.now += 30

                def resume(batch):
                    collect_object(root, batch, 1024, 1024, opener=source, reuse_existing=True)

                result = run_next(self.store, self.fail, resume_object=resume)
                self.assertEqual(result["id"], job_id)
                self.assertEqual(result["state"], "failed" if published else "completed")
                self.assertEqual(result["next_object"], int(not published))
                self.assertEqual(source.requests, [] if published else [(RESET, key)])

    def test_worker_collects_and_verifies_existing_batch(self):
        from tests.test_bulk_download import Source, RESET, KEYS, PAYLOADS, archive

        spec = importlib.util.spec_from_file_location(
            "import_job_worker", Path(__file__).resolve().parents[2] / "tools" / "imports/job-worker.py")
        worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(worker)
        obj = {"reset_date": RESET, "object_key": archive.PREFIX + RESET + "/" + KEYS[0],
               "size_bytes": len(PAYLOADS[KEYS[0]]), "first_ledger": 2, "last_ledger": 2}
        source = Source()
        root = self.root / "archive"

        def process(batch):
            worker.collect_object(root, batch, 1024, 1024, opener=source)

        self.store.enqueue({"scan_id": 42, "objects": [obj]})
        self.assertEqual(run_next(self.store, process)["state"], "completed")
        self.assertEqual(source.requests, [(RESET, KEYS[0])])
        self.store.enqueue({"scan_id": 42, "objects": [obj]})
        self.assertEqual(run_next(self.store, process)["state"], "completed")
        self.assertEqual(source.requests, [(RESET, KEYS[0])] * 2)
        artifact = root / archive.backup_path(RESET, KEYS[0]) / KEYS[0]
        original = artifact.read_bytes()
        source.payloads[KEYS[0]] = original + b"conflicting version"
        self.store.enqueue({"scan_id": 42, "objects": [obj]})
        self.assertEqual(run_next(self.store, process)["state"], "failed")
        self.assertEqual(artifact.read_bytes(), original)
        self.assertEqual(len(list(artifact.parent.parent.glob(".*.conflict-*"))), 1)
        artifact.write_bytes(b"x" * artifact.stat().st_size)
        self.store.enqueue({"scan_id": 42, "objects": [obj]})
        self.assertEqual(run_next(self.store, process)["state"], "failed")
        self.assertEqual(source.requests, [(RESET, KEYS[0])] * 3)
