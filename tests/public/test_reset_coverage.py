"""HTTP regressions for the read-only, reset-qualified public coverage API."""

from contextlib import closing
from datetime import date, timedelta
from urllib.parse import urlencode
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import csv
import io
import importlib.util
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
import sqlite3
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import public_reset_coverage as coverage

spec = importlib.util.spec_from_file_location(
    "source_inventory_api_reset_coverage", ROOT / "tools" / "source-inventory-api.py"
)
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)

EMPTY = "2026-02-13"
OLDER = "2026-05-15"
RESET = "2026-08-14"
STAMP = "2026-08-15T00:00:00+00:00"


class ResetCoverageAPITest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.source_db = root / "objects.sqlite3"
        self.resets_db = root / "resets.sqlite3"
        self.imported = root / "imported.json"
        with closing(sqlite3.connect(self.source_db)) as connection, connection:
            connection.executescript("""
                CREATE TABLE source_scans (
                    id INTEGER PRIMARY KEY, source TEXT, observed_at TEXT
                );
                CREATE TABLE source_objects (
                    source TEXT, reset_date TEXT, first_ledger INTEGER,
                    last_ledger INTEGER, size_bytes INTEGER, last_seen_scan INTEGER
                );
            """)
            connection.executemany(
                "INSERT INTO source_scans VALUES (?, ?, ?)",
                [(1, coverage.SOURCE, STAMP), (2, coverage.SOURCE, STAMP)]
            )
            connection.executemany(
                "INSERT INTO source_objects VALUES (?, ?, ?, ?, ?, ?)",
                [(coverage.SOURCE, OLDER, 2, 3, 10, 1),
                 (coverage.SOURCE, RESET, 20, 22, 100, 1),
                 (coverage.SOURCE, RESET, 2, 4, 20, 2),
                 (coverage.SOURCE, RESET, 4, 6, 30, 2),
                 (coverage.SOURCE, RESET, 10, 12, 40, 2)]
            )
        with closing(sqlite3.connect(self.resets_db)) as connection, connection:
            connection.executescript("""
                CREATE TABLE discovered_resets (
                    source TEXT, reset_date TEXT, first_seen_at TEXT,
                    last_seen_at TEXT, last_checked_at TEXT,
                    upstream_visible INTEGER, batch_count INTEGER,
                    size_bytes INTEGER, first_available_ledger INTEGER,
                    last_available_ledger INTEGER
                );
            """)
            connection.executemany(
                "INSERT INTO discovered_resets VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(coverage.SOURCE, EMPTY, STAMP, STAMP, STAMP, 1, 0, 0, None, None),
                 (coverage.SOURCE, OLDER, STAMP, STAMP, STAMP, 0, 1, 10, 2, 3),
                 (coverage.SOURCE, RESET, STAMP, STAMP, STAMP, 1, 3, 90, 2, 12)]
            )
        self.imported.write_text(json.dumps({
            "schema": "stellar-testnet-archive-coverage-v1",
            "resets": [
                {"reset_date": OLDER, "ranges": [[2, 3]]},
                {"reset_date": RESET, "ranges": [[3, 5], [11, 11]]},
            ],
        }), encoding="utf-8")
        self.serve()

    def serve(self):
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            api.handler(self.source_db, self.resets_db, self.imported)
        )
        self.port = server.server_port
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def request(self, path, method="GET", raw_body=False):
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=5)) as connection:
            connection.request(method, path)
            response = connection.getresponse()
            raw = response.read()
            return (response.status, (raw if raw_body else json.loads(raw)) if raw else None,
                    dict(response.getheaders()))

    def run_documented_example(self, language, command):
        if not shutil.which(command[0]):
            self.skipTest(f"{command[0]} is not installed")
        document = (ROOT / "research" / "public" / "public-api-examples.md").read_text(encoding="utf-8")
        blocks = re.findall(r"^```" + language + r"\n(.*?)^```$", document, re.M | re.S)
        self.assertEqual(len(blocks), 1)
        environment = dict(os.environ, API_BASE_URL=f"http://127.0.0.1:{self.port}", RESET=RESET)
        result = subprocess.run(
            command, input=blocks[0], text=True, capture_output=True,
            env=environment, timeout=30, check=True,
        )
        resets, coverage_result = map(json.loads, result.stdout.splitlines())
        self.assertEqual([item["reset_date"] for item in resets["resets"]],
                         [EMPTY, OLDER, RESET])
        self.assertEqual(coverage_result["reset"]["reset_date"], RESET)
        self.assertEqual(coverage_result["reset"]["source_ranges"], [[2, 6], [10, 12]])

    def test_documented_python_example(self):
        self.run_documented_example("python", [sys.executable, "-"])

    def test_documented_javascript_example(self):
        self.run_documented_example("javascript", ["node", "--input-type=module"])

    def test_documented_curl_example(self):
        if not shutil.which("curl"):
            self.skipTest("curl is not installed")
        self.run_documented_example("bash", ["bash", "-s"])

    def test_resets_include_empty_and_disappeared_prefixes(self):
        before = (self.source_db.read_bytes(), self.resets_db.read_bytes())
        with patch.object(api.archive, "inventory", side_effect=AssertionError("No upstream requests")):
            status, result, headers = self.request("/api/v1/resets")
            self.assertEqual(status, 200)
            self.assertEqual(result["source_scan_id"], 2)
            self.assertEqual(result["source_observed_at"], STAMP)
            self.assertEqual([item["reset_date"] for item in result["resets"]],
                             [EMPTY, OLDER, RESET])
            self.assertEqual(result["resets"][0]["batch_count"], 0)
            self.assertIsNone(result["resets"][0]["first_available_ledger"])
            self.assertFalse(result["resets"][1]["upstream_visible"])
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")
            status, filtered, _ = self.request("/api/v1/resets?reset=" + RESET)
            self.assertEqual(status, 200)
            self.assertEqual(len(filtered["resets"]), 1)
            status, detail, _ = self.request("/api/v1/resets/" + RESET)
            self.assertEqual(status, 200)
            self.assertEqual(detail["reset"]["reset_date"], RESET)
            self.assertNotIn("resets", detail)
        self.assertEqual((self.source_db.read_bytes(), self.resets_db.read_bytes()), before)

    def test_exact_source_ranges_are_not_imported_or_verified(self):
        status, report, _ = self.request("/api/v1/coverage")
        self.assertEqual(status, 200)
        data = {row["reset_date"]: row for row in report["resets"]}
        self.assertEqual(data[RESET]["source_ranges"], [[2, 6], [10, 12]])
        self.assertEqual(data[RESET]["listed_object_count"], 3)
        self.assertEqual(data[RESET]["listed_compressed_bytes"], 90)
        self.assertEqual(data[RESET]["source_ledger_count"], 8)
        self.assertEqual(data[RESET]["source_missing_ranges"], [[7, 9]])
        self.assertEqual(data[RESET]["source_assessed_through"], 12)
        self.assertTrue(data[RESET]["source_tail_unknown"])
        self.assertEqual(data[RESET]["imported_ranges"], [[3, 5], [11, 11]])
        self.assertEqual(data[RESET]["imported_ledger_count"], 4)
        self.assertEqual(data[RESET]["unimported_source_ranges"],
                         [[2, 2], [6, 6], [10, 10], [12, 12]])
        self.assertEqual(data[OLDER]["source_ranges"], [])
        self.assertEqual(data[OLDER]["imported_ranges"], [[2, 3]])
        self.assertEqual(data[EMPTY]["source_ranges"], [])
        self.assertEqual(data[EMPTY]["imported_ranges"], [])
        self.assertIsNone(data[EMPTY]["source_assessed_through"])
        status, filtered, _ = self.request("/api/v1/coverage?reset=" + RESET)
        self.assertEqual(status, 200)
        self.assertEqual(len(filtered["resets"]), 1)
        status, detail, _ = self.request("/api/v1/coverage/" + RESET)
        self.assertEqual(status, 200)
        self.assertEqual(detail["reset"], data[RESET])

    def test_invalid_or_absent_imported_snapshot_is_unknown_not_zero(self):
        self.imported.write_text('{"schema":"invalid","resets":[]}', encoding="utf-8")
        status, report, _ = self.request("/api/v1/coverage/" + RESET)
        self.assertEqual(status, 200)
        item = report["reset"]
        self.assertEqual(item["imported_state"], "unknown")
        self.assertIsNone(item["imported_ranges"])
        self.assertIsNone(item["imported_ledger_count"])
        self.assertIsNone(item["unimported_source_ranges"])
        self.imported.write_text(json.dumps({
            "schema": "stellar-testnet-archive-coverage-v1", "resets": []
        }), encoding="utf-8")
        status, report, _ = self.request("/api/v1/coverage/" + RESET)
        self.assertEqual(status, 200)
        self.assertEqual(report["reset"]["imported_state"], "known")
        self.assertEqual(report["reset"]["imported_ranges"], [])
        self.assertEqual(report["reset"]["unimported_source_ranges"],
                         [[2, 6], [10, 12]])
        self.imported.unlink()
        self.assertIsNone(self.request("/api/v1/coverage/" + RESET)[1]["reset"]["imported_ranges"])

    def test_reset_and_coverage_exports(self):
        before = (self.source_db.read_bytes(), self.resets_db.read_bytes())
        for resource in ("resets", "coverage"):
            for suffix in ("", "?reset=" + RESET, "/" + RESET):
                with self.subTest(resource=resource, suffix=suffix):
                    path = "/api/v1/" + resource + suffix
                    separator = "&" if "?" in path else "?"
                    _, expected, _ = self.request(path)
                    status, exported, headers = self.request(path + separator + "format=json")
                    self.assertEqual((status, exported), (200, expected))
                    self.assertEqual(headers["Content-Disposition"],
                                     f'attachment; filename="testnet-{resource}.json"')
                    status, raw, headers = self.request(
                        path + separator + "format=csv", raw_body=True
                    )
                    self.assertEqual(status, 200)
                    self.assertEqual(headers["Content-Type"], "text/csv; charset=utf-8")
                    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8"))))
                    records = expected.get("resets", [expected.get("reset")])
                    self.assertEqual([row["reset_date"] for row in rows],
                                     [row["reset_date"] for row in records])
                    self.assertEqual(rows[-1]["source_scan_id"], "2")
                    if resource == "coverage":
                        self.assertEqual(json.loads(rows[-1]["source_ranges"]),
                                         records[-1]["source_ranges"])
        status, error, headers = self.request("/api/v1/coverage/2026-01-01?format=csv")
        self.assertEqual(status, 404)
        self.assertNotIn("Content-Disposition", headers)
        self.assertEqual((self.source_db.read_bytes(), self.resets_db.read_bytes()), before)

    def test_default_collection_ceiling_and_continuation(self):
        with closing(sqlite3.connect(self.resets_db)) as connection, connection:
            connection.executemany(
                "INSERT INTO discovered_resets VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(coverage.SOURCE, (date(2030, 1, 1) + timedelta(days=i)).isoformat(),
                  STAMP, STAMP, STAMP, 1, 0, 0, None, None)
                 for i in range(1000)]
            )
        for route in (coverage.RESETS_ROUTE, coverage.COVERAGE_ROUTE):
            with self.subTest(route=route):
                status, page, _ = self.request(route)
                self.assertEqual(status, 200)
                self.assertEqual(len(page["resets"]), 1000)
                self.assertIsNotNone(page["next_cursor"])
                status, tail, _ = self.request(route + "?" + urlencode(
                    {"cursor": page["next_cursor"]}))
                self.assertEqual(status, 200)
                self.assertEqual(len(tail["resets"]), 3)
                self.assertIsNone(tail["next_cursor"])
                dates = [row["reset_date"] for row in page["resets"] + tail["resets"]]
                self.assertEqual(dates, sorted(set(dates)))
                self.assertEqual(self.request(route + "?limit=1001")[0], 400)

    def test_validation_and_read_only_http_contract(self):
        for route in (
            "/api/v1/resets?unknown=1", "/api/v1/resets?reset=",
            "/api/v1/coverage?reset=2026-02-30",
            "/api/v1/coverage?reset=" + RESET + "&reset=" + OLDER,
            "/api/v1/coverage/" + RESET + "?reset=" + RESET,
            "/api/v1/coverage/../../secret",
            "/api/v1/resets/not-a-date",
        ):
            with self.subTest(route=route):
                self.assertEqual(self.request(route)[0], 400)
        self.assertEqual(self.request("/api/v1/coverage/not-a-date")[0], 400)
        self.assertEqual(self.request("/api/v1/resets?reset=2026-01-01")[0], 404)
        status, result, _ = self.request("/api/v1/coverage/2026-01-01")
        self.assertEqual(status, 404)
        self.assertEqual(result, {"error": {"code": "not_found", "message": "Unknown reset",
                                            "detail_code": "unknown_reset", "status": 404}})
        self.assertEqual(self.request("/api/v1/coverage-extra")[0], 404)
        status, result, headers = self.request("/api/v1/coverage", "HEAD")
        self.assertEqual((status, result), (200, None))
        self.assertEqual(headers["Cache-Control"], "no-store")
        for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
            status, _, headers = self.request("/api/v1/coverage", method)
            self.assertEqual(status, 405)
            self.assertEqual(headers["Allow"], "GET, HEAD")

    def test_missing_sources_are_unavailable_without_creating_files(self):
        self.resets_db.unlink()
        self.assertEqual(self.request("/api/v1/resets")[0], 503)
        self.assertFalse(self.resets_db.exists())
        self.assertEqual(coverage.read_endpoint(
            self.source_db, None, None, coverage.RESETS_ROUTE
        )[0], 503)
        with closing(sqlite3.connect(self.source_db)) as connection, connection:
            connection.execute("DELETE FROM source_scans")
        self.assertEqual(self.request("/api/v1/coverage")[0], 503)


if __name__ == "__main__":
    unittest.main()
