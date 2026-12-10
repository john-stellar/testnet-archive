"""Exercise the real administrator dashboard, resolver and job API together."""

import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode

from tests.admin.test_admin_auth import DIGEST, TOKEN, admin_auth, request
from import_budget import STORAGE_LIMIT, STORAGE_RATE
from import_jobs import JOBS_ENV, JOBS_ROUTE
from import_object_resolution import BYTE_LIMIT_ENV, RESOLVE_ROUTE, SOURCE
from import_time_range import SCHEMA, TIME_ROUTE


DASHBOARD = "/admin/imports"
BATCHES = DASHBOARD + "/batches"
RESET = "2025-06-18"
OTHER = "2025-09-01"
ORIGIN = "https://admin.example.test"
PREFIX = "v1.1/stellar/ledgers/testnet/"
RANGES = [{"reset_date": RESET, "first_ledger": 5, "last_ledger": 10}]
SELECTION_QUERY = urlencode({"ranges": json.dumps(RANGES)})
PREVIEW = DASHBOARD + "/boundary-preview/" + RESET + "/5/10"
TIME_QUERY = urlencode({"start": "1970-01-01T00:03:20Z",
                        "end": "1970-01-01T00:05:00Z"})


class AdminDashboardIntegrationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.inventory = root / "inventory.sqlite"
        self.jobs = root / "jobs.sqlite"
        self.audit = root / "audit.sqlite"
        self.timestamps = root / "timestamps.json"
        self.coverage = root / "coverage.json"
        self.settings = {
            admin_auth.DIGEST_ENV: DIGEST,
            admin_auth.ACCOUNTS_ENV: "administrator",
            admin_auth.AUDIT_ENV: self.audit,
            admin_auth.ORIGIN_ENV: ORIGIN,
            JOBS_ENV: self.jobs,
            "TESTNET_ARCHIVE_SOURCE_INVENTORY_DATABASE": str(self.inventory),
            "TESTNET_ARCHIVE_IMPORT_TIMESTAMPS": str(self.timestamps),
            "TESTNET_ARCHIVE_IMPORTED_COVERAGE_SNAPSHOT": str(self.coverage),
        }
        relative = "FFFFFFFD--2-10.xdr.zst"
        self.key = PREFIX + RESET + "/" + relative
        self.other_key = PREFIX + OTHER + "/" + relative
        with sqlite3.connect(self.inventory) as db:
            db.executescript("""
                CREATE TABLE source_scans (id INTEGER PRIMARY KEY, source TEXT, observed_at TEXT);
                CREATE TABLE source_objects (source TEXT, reset_date TEXT, object_key TEXT,
                    relative_key TEXT, first_ledger INTEGER, last_ledger INTEGER, size_bytes INTEGER,
                    compression TEXT, last_seen_scan INTEGER);
            """)
            db.executemany("INSERT INTO source_scans VALUES (?, ?, ?)", [
                (1, SOURCE, "old"), (2, SOURCE, "2026-12-05T00:00:00Z"),
            ])
            db.executemany("INSERT INTO source_objects VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", [
                (SOURCE, RESET, self.key, relative, 2, 10, 100, "zstd", 2),
                (SOURCE, OTHER, self.other_key, relative, 2, 10, 200, "zstd", 2),
                (SOURCE, "2024-01-01", PREFIX + "2024-01-01/" + relative,
                 relative, 2, 10, 300, "zstd", 1),
            ])
        self.timestamps.write_text(json.dumps({"schema": SCHEMA, "objects": [
            {"reset_date": reset, "object_key": key, "first_ledger": 2, "last_ledger": 10,
             "size_bytes": size, "first_close_time": first, "last_close_time": last}
            for reset, key, size, first, last in (
                (RESET, self.key, 100, 100, 200), (OTHER, self.other_key, 200, 301, 400))
        ]}), encoding="utf-8")
        self.coverage.write_text(json.dumps({
            "schema": "stellar-testnet-archive-coverage-v1",
            "resets": [{"reset_date": RESET, "ranges": [[5, 8]]}],
        }), encoding="utf-8")
        self.original = self.source_bytes()
        self.app = admin_auth.create_app(self.settings)

    def source_bytes(self):
        return tuple(path.read_bytes() for path in (self.inventory, self.timestamps, self.coverage))

    def call(self, path=DASHBOARD, method="GET", query="", payload=None, app=None, **overrides):
        raw = b"" if payload is None else json.dumps(payload).encode()
        response = request(app or self.app, **{
            "PATH_INFO": path, "REQUEST_METHOD": method, "QUERY_STRING": query,
            "HTTP_AUTHORIZATION": "Bearer " + TOKEN, "CONTENT_TYPE": "application/json",
            "CONTENT_LENGTH": str(len(raw)), "wsgi.input": io.BytesIO(raw), **overrides,
        })
        self.assertEqual(response["headers"]["Cache-Control"], "no-store")
        for value in (TOKEN, DIGEST, str(self.inventory), str(self.jobs), str(self.audit)):
            self.assertNotIn(value.encode(), response["body"])
        return response

    def test_every_dashboard_route_requires_authentication_and_allowlist(self):
        denied = admin_auth.create_app({**self.settings, admin_auth.ACCOUNTS_ENV: "other-account"})
        routes = [
            (DASHBOARD, "GET", ""), (BATCHES, "GET", ""),
            (BATCHES + "/2/" + RESET + "/0", "GET", ""),
            (PREVIEW, "GET", ""), (TIME_ROUTE, "GET", TIME_QUERY),
            (RESOLVE_ROUTE, "GET", SELECTION_QUERY), (JOBS_ROUTE, "GET", ""),
            (JOBS_ROUTE, "POST", ""), (JOBS_ROUTE + "/1/cancel", "POST", ""),
        ]
        for path, method, query in routes:
            with self.subTest(path=path, method=method):
                args = (path, method, query)
                for header in ("", "Bearer " + "cd" * 32):
                    response = self.call(*args, HTTP_AUTHORIZATION=header,
                                         REMOTE_USER="administrator")
                    self.assertEqual(response["status"], "401 Unauthorized")
                    self.assertNotIn(RESET.encode(), response["body"])
                response = self.call(*args, app=denied, REMOTE_USER="administrator")
                self.assertEqual(response["status"], "403 Forbidden")
                self.assertNotIn(RESET.encode(), response["body"])
                response = self.call(*args, **{"wsgi.url_scheme": "http",
                                               "HTTP_X_FORWARDED_PROTO": "https"})
                self.assertEqual(response["status"], "403 Forbidden")
        self.assertFalse(self.jobs.exists())
        self.assertEqual(self.source_bytes(), self.original)

    def test_dashboard_navigation_and_real_resolution_are_consistent(self):
        dashboard = self.call()
        self.assertEqual(dashboard["status"], "200 OK")
        self.assertIn(b"Import dashboard", dashboard["body"])
        self.assertIn(BATCHES.encode(), dashboard["body"])
        self.assertIn(TIME_ROUTE.encode(), dashboard["body"])
        self.assertIn(b"range-confirmation", dashboard["body"])
        self.assertIn(b'class="range-imported">5\xe2\x80\x938</td>', dashboard["body"])
        self.assertNotIn(b"2024-01-01", dashboard["body"])
        index = self.call(BATCHES)
        self.assertEqual(index["status"], "200 OK")
        batch_path = BATCHES + "/2/" + RESET + "/0"
        self.assertIn(batch_path.encode(), index["body"])
        batches = self.call(batch_path)
        self.assertEqual(batches["status"], "200 OK")
        self.assertIn(self.key.encode(), batches["body"])
        self.assertNotIn(self.other_key.encode(), batches["body"])
        preview = self.call(PREVIEW)
        self.assertEqual(preview["status"], "200 OK")
        self.assertIn(b"No import has started", preview["body"])
        time = self.call(TIME_ROUTE, query=TIME_QUERY)
        self.assertEqual(time["status"], "200 OK")
        self.assertIn(self.key.encode(), time["body"])
        self.assertNotIn(self.other_key.encode(), time["body"])
        resolution = self.call(RESOLVE_ROUTE, query=SELECTION_QUERY)
        self.assertEqual(resolution["status"], "200 OK")
        plan = json.loads(resolution["body"])
        self.assertEqual(plan["scan_id"], 2)
        self.assertEqual(plan["ranges"], RANGES)
        self.assertEqual([obj["object_key"] for obj in plan["objects"]], [self.key])
        self.assertEqual(plan["missing_ranges"], [])
        self.assertEqual(plan["import_size_limits"]["compressed_bytes"], 100)
        self.assertFalse(self.jobs.exists())
        self.assertEqual(self.source_bytes(), self.original)
        for response in (dashboard, index, batches, preview, time):
            self.assertIn("frame-ancestors 'none'", response["headers"]["Content-Security-Policy"])

    def test_real_job_submission_rechecks_limits_and_browser_csrf(self):
        selection = {"scan_id": 2, "ranges": RANGES}
        for headers in ({"HTTP_ORIGIN": ORIGIN}, {"HTTP_ORIGIN": "https://other.example",
                                                "HTTP_X_CSRF_PROTECTION": "1"}):
            self.assertEqual(self.call(JOBS_ROUTE, "POST", payload=selection,
                                       **headers)["status"], "403 Forbidden")
        for settings, expected in (
            ({BYTE_LIMIT_ENV: "99"}, "413 Payload Too Large"),
            ({STORAGE_LIMIT: "0.00", STORAGE_RATE: "1"}, "422 Unprocessable Entity"),
        ):
            app = admin_auth.create_app({**self.settings, **settings})
            self.assertEqual(self.call(RESOLVE_ROUTE, query=SELECTION_QUERY, app=app)["status"], expected)
            self.assertEqual(self.call(JOBS_ROUTE, "POST", payload=selection, app=app)["status"], expected)
        self.assertEqual(self.call(JOBS_ROUTE, "POST", payload={**selection, "scan_id": 1})["status"],
                         "409 Conflict")
        self.assertFalse(self.jobs.exists())
        browser = {"HTTP_ORIGIN": ORIGIN, "HTTP_X_CSRF_PROTECTION": "1",
                   "HTTP_SEC_FETCH_SITE": "same-origin"}
        created = self.call(JOBS_ROUTE, "POST", payload=selection, **browser)
        self.assertEqual(created["status"], "201 Created")
        job = json.loads(created["body"])
        self.assertEqual((job["scan_id"], job["total_objects"], job["state"]), (2, 1, "queued"))
        path = JOBS_ROUTE + "/" + str(job["id"])
        with sqlite3.connect(self.jobs) as db:
            objects = json.loads(db.execute("SELECT objects FROM import_jobs WHERE id = ?",
                                           (job["id"],)).fetchone()[0])
        self.assertEqual([obj["object_key"] for obj in objects], [self.key])
        self.assertEqual(self.call(path + "/cancel", "GET")["status"], "405 Method Not Allowed")
        self.assertEqual(self.call(path + "/cancel", "POST", HTTP_ORIGIN=ORIGIN)["status"],
                         "403 Forbidden")
        self.assertEqual(json.loads(self.call(path)["body"])["state"], "queued")
        for action, state in (("pause", "paused"), ("resume", "queued"), ("cancel", "canceled")):
            self.assertEqual(json.loads(self.call(path + "/" + action, "POST", **browser)["body"])["state"],
                             state)
        self.assertEqual(self.call(path + "/resume", "POST", **browser)["status"], "409 Conflict")
        self.assertEqual(self.source_bytes(), self.original)

    def test_audit_correlates_denied_and_successful_dashboard_requests(self):
        self.assertEqual(self.call(HTTP_AUTHORIZATION="")["status"], "401 Unauthorized")
        self.assertEqual(self.call()["status"], "200 OK")
        with sqlite3.connect(self.audit) as db:
            rows = db.execute("SELECT request_id, route, event, principal, status "
                              "FROM administrator_audit ORDER BY id").fetchall()
        self.assertEqual([row[1:] for row in rows], [
            (DASHBOARD, "denied", None, 401),
            (DASHBOARD, "authenticated", "administrator", None),
            (DASHBOARD, "response", "administrator", 200),
        ])
        self.assertEqual(rows[1][0], rows[2][0])
        self.assertNotEqual(rows[0][0], rows[1][0])
        self.assertFalse(self.jobs.exists())
        self.assertEqual(self.source_bytes(), self.original)
