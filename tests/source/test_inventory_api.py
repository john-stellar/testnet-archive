"""Exercise the public HTTP inventory contract against a real SQLite catalog."""
import csv
import io
import importlib.util
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import sqlite3
from contextlib import closing
from datetime import date
from urllib.parse import urlencode
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

from tests.test_inventory import RESET, OLDER, batch, listing
from archive_pagination import _statement
from public_query import MAX_QUERY_LENGTH, parameters
from tests.source.test_objects import catalog

spec = importlib.util.spec_from_file_location(
    "source_inventory_api", Path(__file__).resolve().parents[2] / "tools" / "source-inventory-api.py"
)
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)


class InventoryAPITest(unittest.TestCase):
    def setUp(self, rate_limiter=None):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.database = Path(folder.name) / "catalog.sqlite3"
        server = ThreadingHTTPServer(("127.0.0.1", 0), api.handler(self.database, rate_limiter=rate_limiter))
        self.port = server.server_port
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)

    def scan(self, *pages):
        responses = iter(pages)
        return catalog.refresh(self.database, opener=lambda url: next(responses))

    def request(self, query="", method="GET", route=api.ROUTE, raw=False, headers=None):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            connection.request(method, route + query, headers=headers or {})
            response = connection.getresponse()
            body = response.read()
            return response.status, (body if raw else json.loads(body)) if body else None, dict(response.getheaders())
        finally:
            connection.close()

    def test_api_v1_discovery_and_error_contract(self):
        for route in ("/api/v1", "/api/v1/"):
            status, payload, headers = self.request(route=route)
            self.assertEqual(status, 200)
            self.assertEqual(payload, {"version": "v1",
                                       "endpoints": {"source_inventory": api.ROUTE,
                                                     "resets": api.RESETS_ROUTE,
                                                     "coverage": api.COVERAGE_ROUTE,
                                                     "provenance": api.PROVENANCE_ROUTE,
                                                     "verifications": api.VERIFICATIONS_ROUTE,
                                                     "contracts": api.CONTRACT_ROUTE,
                                                     "operations": api.OPERATIONS_ROUTE,
                                                     "contract_events": api.EVENTS_ROUTE,
                                                     "transactions": api.TRANSACTIONS_ROUTE,
                                                     "search": api.search.SEARCH_ROUTE,
                                                     "artifact_downloads": api.ARTIFACT_ROUTE,
                                                     "accounts": api.ACCOUNT_ROUTE,
                                                     "manifests": api.MANIFEST_ROUTE,
                                                     "liveness": api.LIVENESS_ROUTE,
                                                     "readiness": api.READINESS_ROUTE}})
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertEqual(self.request(method="HEAD", route=route)[:2], (200, None))
        self.assertFalse(self.database.exists())
        for route, query, code, expected in (
            ("/api/v1", "?test=1", "invalid_request", 400),
            (api.ROUTE, "?limit=0", "invalid_request", 400),
            ("/api/v2", "", "not_found", 404),
            ("/api/v1/nonexistent", "", "not_found", 404),
            (api.ROUTE, "", "unavailable", 503),
            (api.RESETS_ROUTE, "", "unavailable", 503),
            (api.COVERAGE_ROUTE, "", "unavailable", 503),
        ):
            with self.subTest(route=route, query=query):
                status, body, _ = self.request(query, route=route)
                self.assertEqual(status, expected)
                self.assertEqual(body["error"]["code"], code)
                self.assertIsInstance(body["error"]["message"], str)
        for route in ("/api/v1", api.ROUTE):
            status, body, headers = self.request(method="POST", route=route)
            self.assertEqual(status, 405)
            self.assertEqual(body["error"]["code"], "method_not_allowed")
            self.assertEqual(headers["Allow"], "GET, HEAD")

    def test_public_health_endpoints(self):
        live, ready = api.LIVENESS_ROUTE, api.READINESS_ROUTE
        with patch.object(api, "inventory", side_effect=AssertionError("liveness accessed storage")):
            status, payload, headers = self.request(route=live)
            self.assertEqual((status, payload), (200, {"status": "live"}))
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
            head_status, body, head_headers = self.request(method="HEAD", route=live)
            self.assertEqual((head_status, body), (200, None))
            self.assertEqual(head_headers["Content-Length"], headers["Content-Length"])
        status, payload, headers = self.request(route=ready)
        self.assertEqual(status, 503)
        self.assertEqual(payload["error"]["detail_code"], "catalog_unavailable")
        self.assertNotIn(str(self.database), json.dumps(payload))
        self.assertFalse(self.database.exists())
        self.assertEqual(self.request(method="HEAD", route=ready)[:2], (503, None))
        self.database.write_bytes(b"not a sqlite catalog")
        self.assertEqual(self.request(route=ready)[0], 503)
        self.database.unlink()
        self.scan(listing(resets=[RESET]), listing(objects=[(RESET, batch(2, 3), 10)]))
        status, payload, headers = self.request(route=ready)
        self.assertEqual((status, payload), (200, {"status": "ready"}))
        head_status, body, head_headers = self.request(method="HEAD", route=ready)
        self.assertEqual((head_status, body), (200, None))
        self.assertEqual(head_headers["Content-Length"], headers["Content-Length"])
        for route in (live, ready):
            self.assertEqual(self.request("?unexpected=1", route=route)[0], 400)
            self.assertEqual(self.request(method="POST", route=route)[0], 405)
            status, _, headers = self.request(route=route, headers={"Origin": "https://reader.example"})
            self.assertEqual(status, 200)
            self.assertEqual(headers["Access-Control-Allow-Origin"], "*")
        self.assertEqual(self.request(route=live + "/extra")[0], 404)

    def test_admin_namespace_is_not_dispatched_by_public_service(self):
        routes = ("/admin", "/admin/whoami", "/admin/imports",
                  "/admin/imports/jobs/1/cancel", "/api/v1/admin/imports",
                  "/%61dmin/imports", "/api/v1/source-inventory-extra")
        with patch.object(api, "inventory", side_effect=AssertionError("catalog reached")), \
                patch.object(api, "read_endpoint", side_effect=AssertionError("coverage reached")):
            for route in routes:
                for method in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
                    with self.subTest(route=route, method=method):
                        status, body, headers = self.request(
                            method=method, route=route,
                            headers={"Authorization": "Bearer " + "ab" * 32,
                                     "X-Remote-User": "administrator",
                                     "X-Original-URL": "/admin/imports",
                                     "X-Forwarded-Proto": "https"})
                        self.assertEqual(status, 404)
                        self.assertNotIn("WWW-Authenticate", headers)
                        self.assertEqual(headers["Cache-Control"], "no-store")
                        if method != "HEAD":
                            self.assertEqual(body, {"error": {"code": "not_found", "message": "Unknown endpoint",
                                                              "detail_code": "not_found", "status": 404}})
        self.assertFalse(self.database.exists())

    def test_missing_database_is_not_created_and_empty_scan_is_distinct(self):
        self.assertEqual(self.request()[0], 503)
        self.assertFalse(self.database.exists())
        scan = self.scan(listing())
        status, report, headers = self.request()
        self.assertEqual(status, 200)
        self.assertEqual(report["scan_id"], scan["scan_id"])
        self.assertEqual(report["objects"], [])
        self.assertIsNone(report["next_offset"])
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_pagination_filters_and_retained_observations(self):
        key = batch(2, 3)
        self.scan(listing(resets=[OLDER, RESET]),
                  listing(objects=[(OLDER, key, 10)]),
                  listing(objects=[(RESET, key, 20), (RESET, batch(4, 5), 30)]))
        self.scan(listing(resets=[RESET]), listing(objects=[(RESET, key, 20)]))
        with patch.object(api.archive, "inventory", side_effect=AssertionError("no upstream request")):
            status, first, _ = self.request("?limit=1")
            self.assertEqual(status, 200)
            self.assertEqual(first["objects"][0]["reset_date"], OLDER)
            self.assertEqual(
                first["objects"][0]["record_id"],
                "downloads.html?" + urlencode({"reset": OLDER, "key": key}),
            )
            self.assertNotIn("scan_id", first["objects"][0]["record_id"])
            self.assertNotIn("amazonaws", first["objects"][0]["record_id"])
            self.assertFalse(first["objects"][0]["listed_in_latest_scan"])
            self.assertEqual(first["objects"][0]["size_bytes"], 10)
            self.assertEqual(first["objects"][0]["first_seen_at"], first["objects"][0]["last_seen_at"])
            offset, scan = first["next_offset"], first["scan_id"]
            status, second, _ = self.request(f"?limit=2&offset={offset}&scan_id={scan}")
            self.assertEqual(status, 200)
            self.assertEqual(len(second["objects"]), 2)
            self.assertIsNone(second["next_offset"])
            self.assertEqual(len(self.request("?status=missing")[1]["objects"]), 2)
            self.assertEqual(len(self.request(f"?reset={RESET}&status=listed")[1]["objects"]), 1)
        self.scan(listing())
        self.assertEqual(self.request(f"?offset=1&scan_id={scan}")[0], 409)

    def test_cursor_pagination_and_scan_scope(self):
        key = batch(2, 3)
        self.scan(listing(resets=[OLDER, RESET]),
                  listing(objects=[(OLDER, key, 10)]),
                  listing(objects=[(RESET, key, 20), (RESET, batch(4, 5), 30),
                                   (RESET, batch(6, 7), 40)]))
        for filters in ({}, {"reset": RESET}, {"status": "listed"}):
            with self.subTest(filters=filters):
                expected = self.request("?" + urlencode(filters))[1]["objects"]
                query = {**filters, "limit": 1}
                seen = []
                while True:
                    status, page, _ = self.request("?" + urlencode(query))
                    self.assertEqual(status, 200)
                    seen.extend(page["objects"])
                    if not page["next_cursor"]:
                        break
                    query["cursor"] = page["next_cursor"]
                    self.assertLess(len(seen), len(expected))
                    self.assertNotIn("offset", query)
                self.assertEqual(seen, expected)
                self.assertIsNone(page["next_offset"])
        first = self.request("?limit=1")[1]
        token = first["next_cursor"]
        for extra in ({"status": "missing"}, {"reset": RESET}, {"offset": 0},
                      {"scan_id": first["scan_id"] + 1}):
            self.assertEqual(self.request("?" + urlencode(
                {"cursor": token, **extra}))[0], 400)
        for invalid in ("!", "e30", "A" * 2049, ""):
            self.assertEqual(self.request("?" + urlencode({"cursor": invalid}))[0], 400)
        _, after = api.decode_cursor(token, None, "all")
        with closing(sqlite3.connect(self.database)) as db:
            statement, args = api.page_statement(None, "all", 1, 0, after)
            self.assertNotIn("OFFSET", statement)
            plan = " ".join(row[3] for row in db.execute("EXPLAIN QUERY PLAN " + statement, args))
            self.assertIn("SEARCH objects USING INDEX", plan)
            self.assertIn("(reset_date,object_key)>(?,?)", plan.replace(" ", ""))
        self.scan(listing())
        self.assertEqual(self.request("?" + urlencode({"cursor": token}))[0], 409)

    def test_download_formats_preserve_filters_and_page_boundaries(self):
        self.scan(listing(resets=[RESET]),
                  listing(objects=[(RESET, batch(2, 3), 20), (RESET, batch(4, 5), 30)]))
        before = self.database.read_bytes()
        query = f"?reset={RESET}&status=listed&limit=1"
        _, expected, _ = self.request(query)
        status, exported, headers = self.request(query + "&format=json")
        self.assertEqual((status, exported), (200, expected))
        self.assertEqual(headers["Content-Disposition"],
                         'attachment; filename="testnet-source-inventory.json"')
        status, raw, headers = self.request(query + "&format=csv", raw=True)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "text/csv; charset=utf-8")
        self.assertEqual(headers["Content-Disposition"],
                         'attachment; filename="testnet-source-inventory.csv"')
        rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8"))))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["object_key"], expected["objects"][0]["object_key"])
        self.assertEqual(rows[0]["record_id"], expected["objects"][0]["record_id"])
        self.assertEqual(rows[0]["listed_in_latest_scan"], "true")
        self.assertEqual(headers["X-Archive-Next-Cursor"], expected["next_cursor"])
        self.assertEqual(headers["X-Archive-Scan-Id"], str(expected["scan_id"]))
        self.assertEqual(headers["Content-Length"], str(len(raw)))
        status, body, head = self.request(query + "&format=csv", method="HEAD", raw=True)
        self.assertEqual((status, body), (200, None))
        self.assertEqual(head["Content-Length"], headers["Content-Length"])
        next_query = query + "&cursor=" + headers["X-Archive-Next-Cursor"] + "&format=csv"
        status, raw, headers = self.request(next_query, raw=True)
        self.assertEqual(status, 200)
        self.assertNotIn("X-Archive-Next-Cursor", headers)
        self.assertEqual(len(list(csv.DictReader(io.StringIO(raw.decode("utf-8"))))), 1)
        _, empty, _ = self.request("?status=missing&format=csv", raw=True)
        self.assertEqual(list(csv.DictReader(io.StringIO(empty.decode("utf-8")))), [])
        self.assertIn(b"object_key", empty)
        for bad in ("?format=xml", "?format=", "?format=csv&format=json",
                    "?format=csv&limit=0", "?format=csv&limit=1&limit=2"):
            status, error, headers = self.request(bad)
            self.assertEqual(status, 400)
            self.assertIn("error", error)
            self.assertNotIn("Content-Disposition", headers)
        self.assertEqual(self.database.read_bytes(), before)
        self.scan(listing())
        status, error, headers = self.request(next_query)
        self.assertEqual(status, 409)
        self.assertNotIn("Content-Disposition", headers)

    def assert_error(self, response, status, code, message):
        actual, payload, headers = response
        self.assertEqual(actual, status)
        categories = {400: "invalid_request", 404: "not_found", 405: "method_not_allowed",
                      409: "conflict", 500: "internal_error", 503: "unavailable"}
        self.assertEqual(payload, {"error": {"code": categories[status], "message": message,
                                             "detail_code": code, "status": status}})
        self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")

    def test_encoded_response_limit_and_head(self):
        self.scan(listing(resets=[RESET]),
                  listing(objects=[(RESET, batch(2, 3), 20), (RESET, batch(4, 5), 30)]))
        for query in ("", "?format=json", "?format=csv"):
            with self.subTest(query=query):
                status, raw, _ = self.request(query, raw=True)
                self.assertEqual(status, 200)
                with patch.object(api, "MAX_RESPONSE_BYTES", len(raw)):
                    self.assertEqual(self.request(query, raw=True)[:2], (200, raw))
                with patch.object(api, "MAX_RESPONSE_BYTES", len(raw) - 1):
                    status, payload, headers = self.request(query)
                    self.assertEqual(status, 422)
                    self.assertEqual(payload["error"]["detail_code"], "response_too_large")
                    self.assertNotIn("Content-Disposition", headers)
                    self.assertNotIn("X-Archive-Next-Cursor", headers)
                    self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")
                    head_status, body, head = self.request(query, method="HEAD")
                    self.assertEqual((head_status, body), (422, None))
                    self.assertEqual(head["Content-Length"], headers["Content-Length"])

    def test_standard_error_responses(self):
        self.assert_error(self.request(), 503, "catalog_unavailable",
                          "Public catalog unavailable")
        self.scan(listing())
        self.assert_error(self.request("?limit=secret"), 400, "invalid_query",
                          "Invalid public API query")
        self.assert_error(self.request(route="/unknown"), 404, "not_found",
                          "Unknown endpoint")
        self.assert_error(self.request(method="TRACE"), 405, "method_not_allowed",
                          "Read-only endpoint")
        self.assert_error(self.request(method="POST"), 405, "method_not_allowed",
                          "Read-only endpoint")
        self.assert_error(self.request("?scan_id=999"), 409, "inventory_changed",
                          "Inventory changed; restart pagination")
        self.assert_error(self.request(route="/api/v1/resets"), 503,
                          "reset_catalog_unconfigured", "Reset discovery catalog is not configured")
        with patch.object(api, "inventory", side_effect=RuntimeError("private database path")):
            with self.assertLogs(level="ERROR"):
                self.assert_error(self.request(), 500, "internal_error",
                                  "Internal server error")
        with closing(sqlite3.connect(self.database)) as db:
            db.execute("DELETE FROM source_scans")
            db.commit()
        self.assert_error(self.request(), 503, "no_completed_inventory",
                          "No completed source inventory")

        get = self.request("?limit=0")
        status, payload, headers = self.request("?limit=0", method="HEAD")
        self.assertEqual((status, payload), (400, None))
        self.assertEqual(headers["Content-Length"], get[2]["Content-Length"])

    def test_public_query_encoding_and_bounds(self):
        self.scan(listing())
        self.assertEqual(parameters("limit=%31", {"limit"}), {"limit": "1"})
        for query in ("limit=%", "limit=%XZ", "limit=%FF", "limit=%00",
                      "limit=%0A", "limit=%7F", "limit=" + "1" * MAX_QUERY_LENGTH):
            with self.subTest(query=query[:30]):
                with self.assertRaises(ValueError):
                    parameters(query, {"limit"})
                self.assertEqual(self.request("?" + query)[0], 400)
        self.assertEqual(self.request("?limit=%31")[0], 200)
        self.assertEqual(self.request("?format=csv&limit=%FF")[0], 400)

    def test_query_values_remain_bound(self):
        sql, args = api.page_statement(RESET, "listed", 17, 0, None)
        self.assertNotIn(RESET, sql)
        self.assertEqual(args, [api.SOURCE, RESET, 1, 18])
        self.assertEqual(sql.count("?"), len(args))
        reset = date.fromisoformat(RESET)
        columns = ("reset_date", "ledger_sequence")
        sql, args = _statement("archive_ledger_headers", columns, columns,
                               reset, None, None, (reset, 17), 23)
        self.assertEqual(args, (reset, 17, 24))
        self.assertNotIn(RESET, sql)
        self.assertEqual(sql.count("%s"), len(args))

    def test_reject_invalid_queries_and_writes(self):
        self.scan(listing())
        before = self.database.read_bytes()
        for query in ("?limit=0", "?limit=1001", "?offset=-1", "?offset=1",
                      "?reset=2026-02-30", "?status=unknown", "?limit=1&limit=2",
                      "?path=other", "?reset=%27%20OR%201%3D1", "?scan_id=0"):
            with self.subTest(query=query):
                self.assertEqual(self.request(query)[0], 400)
        for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
            status, _, headers = self.request(method=method)
            self.assertEqual(status, 405)
            self.assertEqual(headers["Allow"], "GET, HEAD")
        self.assertEqual(self.request(route="/")[0], 404)
        self.assertEqual(self.request(method="HEAD")[:2], (200, None))
        self.assertEqual(self.database.read_bytes(), before)



class PublicRateLimitTest(unittest.TestCase):
    def test_limit_shared_across_routes_and_methods(self):
        now = [0]
        limiter = api.PublicRateLimiter(limit=2, window=60, clock=lambda: now[0])
        fixture = InventoryAPITest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp(rate_limiter=limiter)
        self.assertEqual(fixture.request(route="/api/v1")[0], 200)
        self.assertEqual(fixture.request(route="/api/v1", method="HEAD")[0], 200)
        with patch.object(api, "inventory", side_effect=AssertionError("catalog reached")):
            status, body, headers = fixture.request()
            self.assertEqual(status, 429)
            self.assertEqual(body, {"error": {"code": "rate_limited",
                                             "message": "Public API rate limit exceeded",
                                             "detail_code": "rate_limited", "status": 429}})
            self.assertEqual(headers["Retry-After"], "60")
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertEqual(fixture.request(method="HEAD")[:2], (429, None))
            self.assertEqual(fixture.request(method="POST")[0], 429)
        self.assertEqual(fixture.request(route="/admin")[0], 404)
        now[0] = 59.5
        self.assertEqual(fixture.request(route="/api/v1")[2]["Retry-After"], "1")
        now[0] = 60
        self.assertEqual(fixture.request(route="/api/v1")[0], 200)

    def test_invalid_queries_consume_rate_limit(self):
        limiter = api.PublicRateLimiter(limit=1, window=60, clock=lambda: 0)
        fixture = InventoryAPITest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp(rate_limiter=limiter)
        self.assertEqual(fixture.request("?limit=%FF")[0], 400)
        self.assertEqual(fixture.request("?limit=1")[0], 429)

    def test_bounded_independent_windows(self):
        now = [0]
        limiter = api.PublicRateLimiter(limit=1, window=60, max_clients=2,
                                        clock=lambda: now[0])
        self.assertEqual(limiter.retry_after("peer-a"), 0)
        self.assertEqual(limiter.retry_after("peer-b"), 0)
        self.assertEqual(limiter.retry_after("peer-a"), 60)
        self.assertEqual(limiter.retry_after("peer-c"), 60)
        self.assertEqual(len(limiter.clients), 2)
        now[0] = 60
        self.assertEqual(limiter.retry_after("peer-c"), 0)
        self.assertEqual(len(limiter.clients), 1)


if __name__ == "__main__":
    unittest.main()
