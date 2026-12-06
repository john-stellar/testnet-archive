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

from tools.import_jobs import JobStore, JOBS_ENV, JOBS_ROUTE, run_next
from tools.admin_auth import create_app, ACCOUNTS_ENV, DIGEST_ENV, AUDIT_ENV


PLAN = {"scan_id": 42, "objects": [{"object_key": "a"}, {"object_key": "b"}]}


class ImportJobsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = JobStore(self.root / "jobs.sqlite")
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

        result = run_next(self.store, fail)
        self.assertEqual((result["state"], result["next_object"]), ("failed", 0))
        self.assertIsNone(run_next(self.store, self.fail))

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

    def test_worker_collects_and_verifies_existing_batch(self):
        from test_bulk_download import Source, RESET, KEYS, PAYLOADS, archive

        spec = importlib.util.spec_from_file_location(
            "import_job_worker", Path(__file__).resolve().parents[1] / "tools" / "import-job-worker.py")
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
