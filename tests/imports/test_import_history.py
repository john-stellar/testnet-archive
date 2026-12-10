"""Offline regression coverage for the durable import history and protected search."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.admin.test_admin_auth import DIGEST, TOKEN, admin_auth, request
from tests.test_bulk_download import bulk, Source, RESET, KEYS
from import_history import HISTORY_ENV, HISTORY_ROUTE, QUEUE_HISTORY_ROUTE, ImportHistory, search_history
from import_jobs import FAILED_BATCH_ROUTE, JobStore, JOBS_ENV, run_next


class ImportHistoryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / ".import-history.sqlite3"
        self.settings = {admin_auth.DIGEST_ENV: DIGEST, admin_auth.ACCOUNTS_ENV: "administrator",
                         admin_auth.AUDIT_ENV: self.root / "audit.sqlite3", HISTORY_ENV: str(self.path)}

    def collect(self, source, reset=RESET):
        with patch.dict("os.environ", {HISTORY_ENV: str(self.path)}):
            return bulk.collect_bulk(self.root, reset, opener=source, attempts=1)

    def test_real_jobs_and_restarts(self):
        source = Source()
        source.fail = KEYS[1]
        self.collect(source)
        source.fail = None
        self.collect(source)
        jobs = search_history(self.path)["jobs"]
        self.assertEqual([row["status"] for row in jobs], ["completed", "failed"])
        self.assertEqual([row["downloaded"] for row in jobs], [1, 1])
        self.assertEqual([row["reused"] for row in jobs], [1, 0])
        self.assertNotEqual(jobs[0]["job_id"], jobs[1]["job_id"])
        self.assertEqual(len(search_history(self.path, "q=" + RESET)["jobs"]), 2)
        self.assertEqual(search_history(self.path, "q=" + jobs[0]["job_id"])["jobs"], jobs[:1])
        self.assertEqual(search_history(self.path, "status=failed")["jobs"], jobs[1:])
        first = search_history(self.path, "limit=1")
        self.assertEqual(search_history(self.path, "before=" + str(first["next_before"]))["jobs"], jobs[1:])

    def test_interrupted_and_unfinished_jobs_preserved(self):
        def stop(url):
            raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.collect(stop)
        history = ImportHistory(self.path)
        running = history.start(None)
        jobs = search_history(self.path)["jobs"]
        self.assertEqual([row["status"] for row in jobs], ["running", "interrupted"])
        self.assertEqual(jobs[0]["job_id"], running)
        self.assertIsNone(jobs[0]["finished_at"])
        self.assertIsNone(jobs[1]["downloaded"])

    def test_authentication_validation_and_read_only_search(self):
        app = admin_auth.create_app(self.settings)
        auth = {"HTTP_AUTHORIZATION": "Bearer " + TOKEN, "PATH_INFO": HISTORY_ROUTE}
        self.assertEqual(request(app, PATH_INFO=HISTORY_ROUTE)["status"], "401 Unauthorized")
        self.assertEqual(request(app, **auth)["status"], "503 Service Unavailable")
        self.assertFalse(self.path.exists())
        ImportHistory(self.path).start(RESET)
        before = self.path.read_bytes()
        response = request(app, **auth, QUERY_STRING="q=" + RESET)
        self.assertEqual(response["status"], "200 OK")
        self.assertEqual(response["headers"]["Cache-Control"], "no-store")
        self.assertEqual(len(json.loads(response["body"])["jobs"]), 1)
        for query in ("status=bad", "q=a&q=b", "limit=0", "token=secret", "before=-1"):
            self.assertEqual(request(app, **auth, QUERY_STRING=query)["status"], "400 Bad Request")
        self.assertEqual(request(app, **auth, QUERY_STRING="q=%27%20OR%201%3D1")["status"], "200 OK")
        self.assertEqual(request(app, **auth, REQUEST_METHOD="POST")["status"], "405 Method Not Allowed")
        self.assertEqual(self.path.read_bytes(), before)

    def test_queue_history_searches_original_persistent_jobs(self):
        self.settings[JOBS_ENV] = self.root / "jobs.sqlite3"
        store = JobStore(self.settings[JOBS_ENV])
        plan = {"scan_id": 42, "objects": [{"reset_date": RESET, "object_key": "a"}]}
        first = store.enqueue(plan)["id"]
        second = store.enqueue(plan)["id"]
        third = store.enqueue({"scan_id": 43, "objects": [{"reset_date": "2026-11-13"}]})["id"]
        store.control(second, "cancel")
        self.assertEqual(run_next(store, lambda obj: None)["state"], "completed")
        store.control(third, "pause")
        before = store.database.read_bytes()
        app = admin_auth.create_app(self.settings)
        auth = {"HTTP_AUTHORIZATION": "Bearer " + TOKEN, "PATH_INFO": QUEUE_HISTORY_ROUTE}

        def page(query=""):
            response = request(app, **auth, QUERY_STRING=query)
            self.assertEqual(response["status"], "200 OK")
            return json.loads(response["body"])

        self.assertEqual([row["id"] for row in page()["jobs"]], [third, second, first])
        self.assertEqual([row["id"] for row in page("q=" + RESET)["jobs"]], [second, first])
        self.assertEqual([row["id"] for row in page("status=canceled")["jobs"]], [second])
        self.assertEqual([row["id"] for row in page("status=paused")["jobs"]], [third])
        self.assertEqual([row["id"] for row in page("q=43")["jobs"]], [third])
        cursor = page("limit=1")["next_before"]
        self.assertEqual([row["id"] for row in page("before=" + str(cursor))["jobs"]], [second, first])
        self.assertEqual(request(app, PATH_INFO=QUEUE_HISTORY_ROUTE)["status"], "401 Unauthorized")
        self.assertEqual(request(app, **auth, QUERY_STRING="status=interrupted")["status"], "400 Bad Request")
        self.assertEqual(request(app, **auth, REQUEST_METHOD="POST")["status"], "405 Method Not Allowed")
        self.assertEqual(store.database.read_bytes(), before)

    def test_failed_batch_queue_is_private_durable_and_paginated(self):
        self.settings[JOBS_ENV] = self.root / "jobs.sqlite3"
        store = JobStore(self.settings[JOBS_ENV])
        first = {"reset_date": RESET, "object_key": "first"}
        failed = {"reset_date": RESET, "object_key": "failed", "first_ledger": 64,
                  "last_ledger": 127, "size_bytes": 42, "private": "not returned"}
        last = {"reset_date": RESET, "object_key": "unattempted"}
        plan = {"scan_id": 42, "objects": [first, failed, last]}
        job = store.enqueue(plan)["id"]

        def collect(obj):
            if obj == failed:
                raise OSError("private failure details")

        self.assertEqual(run_next(store, collect)["state"], "failed")
        other = store.enqueue({"scan_id": 43, "objects": [failed]})["id"]
        self.assertEqual(run_next(store, collect)["state"], "failed")
        store.enqueue(plan)
        before = store.database.read_bytes()
        app = admin_auth.create_app(self.settings)
        auth = {"HTTP_AUTHORIZATION": "Bearer " + TOKEN, "PATH_INFO": FAILED_BATCH_ROUTE}

        def page(query=""):
            response = request(app, **auth, QUERY_STRING=query)
            self.assertEqual(response["status"], "200 OK")
            self.assertEqual(response["headers"]["Cache-Control"], "no-store")
            self.assertNotIn(b"private", response["body"])
            return json.loads(response["body"])

        newest = page("limit=1")
        self.assertEqual(newest["batches"][0]["job_id"], other)
        previous = page("before=" + str(newest["next_before"]))
        self.assertEqual(previous["batches"], [{
            "job_id": job, "scan_id": 42, "object_index": 1,
            "batch": {key: value for key, value in failed.items() if key != "private"},
        }])
        self.assertIsNone(previous["next_before"])
        self.assertEqual(len(page("q=failed")["batches"]), 2)
        self.assertEqual(page("q=unattempted")["batches"], [])
        self.assertEqual(request(app, PATH_INFO=FAILED_BATCH_ROUTE)["status"], "401 Unauthorized")
        self.assertEqual(request(app, **auth, QUERY_STRING="limit=0")["status"], "400 Bad Request")
        self.assertEqual(request(app, **auth, REQUEST_METHOD="POST")["status"], "405 Method Not Allowed")
        self.assertEqual(store.database.read_bytes(), before)
