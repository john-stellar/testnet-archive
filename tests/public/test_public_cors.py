"""Exercise public CORS on real HTTP handlers, using synthetic local data."""

from contextlib import closing, contextmanager
from hashlib import sha256
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from tests.admin.test_admin_auth import request as admin_request, DIGEST, TOKEN
import admin_auth
from tools import tool_path


def load(name):
    spec = importlib.util.spec_from_file_location(name, tool_path(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


inventory = load("source-inventory-api")
statistics = load("archive-statistics-api")
assets = load("asset-activity-api")
ledgers = load("public-ledger-api")
contracts = load("public-contract-activity-api")
ORIGIN = {"Origin": "https://reader.example"}
PREFLIGHT = dict(ORIGIN, **{"Access-Control-Request-Method": "GET"})


@contextmanager
def server(handler):
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as service:
        worker = Thread(target=service.serve_forever, daemon=True)
        worker.start()

        def request(path, method="GET", headers=None):
            with closing(HTTPConnection("127.0.0.1", service.server_port, timeout=5)) as conn:
                conn.request(method, path, headers=headers or {})
                response = conn.getresponse()
                return response.status, response.read(), dict(response.getheaders())

        try:
            yield request
        finally:
            service.shutdown()
            worker.join()


class PublicCorsTest(unittest.TestCase):
    def assert_public(self, headers):
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")
        self.assertNotIn("Access-Control-Allow-Credentials", headers)

    def assert_no_cors(self, headers):
        self.assertFalse(any(name.lower().startswith("access-control-") for name in headers))

    def test_discovery_preflight_errors_and_admin_isolation(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "missing.sqlite3"
            with server(inventory.handler(database)) as request:
                for method in ("GET", "HEAD"):
                    status, body, headers = request("/api/v1", method, ORIGIN)
                    self.assertEqual(status, 200)
                    self.assert_public(headers)
                    if method == "HEAD":
                        self.assertEqual(body, b"")
                status, _, headers = request("/api/v1?unexpected=1", headers=ORIGIN)
                self.assertEqual(status, 400)
                self.assert_public(headers)
                with patch.object(inventory, "inventory", side_effect=AssertionError("preflight read storage")):
                    for method in ("GET", "HEAD"):
                        status, body, headers = request(inventory.ROUTE, "OPTIONS", {
                            **ORIGIN, "Access-Control-Request-Method": method,
                            "Access-Control-Request-Headers": "Range",
                        })
                        self.assertEqual((status, body), (204, b""))
                        self.assert_public(headers)
                        self.assertEqual(headers["Access-Control-Allow-Methods"], "GET, HEAD")
                        self.assertEqual(headers["Access-Control-Allow-Headers"], "Range")
                        self.assertEqual(headers["Cache-Control"], "no-store")
                        self.assertIn("Access-Control-Request-Headers", headers["Vary"])
                    for headers in ({}, {**PREFLIGHT, "Access-Control-Request-Method": "POST"},
                                    {**PREFLIGHT, "Access-Control-Request-Headers": "Authorization"},
                                    {**PREFLIGHT, "Access-Control-Request-Headers": "X-CSRF-Protection"}):
                        status, _, result_headers = request(inventory.ROUTE, "OPTIONS", headers)
                        self.assertEqual(status, 405)
                        self.assert_no_cors(result_headers)
                for path in ("/admin/whoami", "/admin/imports", "/api/v1/admin", "/api/v1/not-found"):
                    for method in ("GET", "HEAD", "OPTIONS"):
                        status, _, headers = request(path, method, PREFLIGHT)
                        self.assertEqual(status, 404)
                        self.assert_no_cors(headers)
                status, _, headers = request(inventory.ROUTE, "POST", ORIGIN)
                self.assertEqual(status, 405)
                self.assert_no_cors(headers)
                status, _, headers = request(inventory.ROUTE, headers=ORIGIN)
                self.assertEqual(status, 503)
                self.assert_public(headers)
            self.assertFalse(database.exists())

    def test_preflight_uses_public_request_budget(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "missing.sqlite3"
            limiter = inventory.PublicRateLimiter(limit=1, window=60, clock=lambda: 0)
            with server(inventory.handler(database, rate_limiter=limiter)) as request:
                self.assertEqual(request(inventory.ROUTE, "OPTIONS", PREFLIGHT)[0], 204)
                self.assertEqual(request(inventory.ROUTE, "OPTIONS", PREFLIGHT)[0], 429)
                self.assertEqual(request(inventory.ROUTE, "GET", ORIGIN)[0], 429)
            self.assertFalse(database.exists())

    def test_standalone_public_services(self):
        for handler, route in (
            (statistics.handler(""), statistics.SUMMARY_ROUTE),
            (assets.handler(), assets.PREFIX + "2025-06-18/native/ledgers"),
            (ledgers.handler(""), "/api/v1/ledgers"),
            (contracts.handler(""), "/api/v1/contracts/example/activity"),
        ):
            with self.subTest(route=route), server(handler) as request:
                status, body, headers = request(route, "OPTIONS", PREFLIGHT)
                self.assertEqual((status, body), (204, b""))
                self.assert_public(headers)
                self.assertEqual(headers["Access-Control-Allow-Methods"], "GET, HEAD")
                status, _, headers = request(route, "OPTIONS", {
                    **PREFLIGHT, "Access-Control-Request-Headers": "Authorization",
                })
                self.assertEqual(status, 405)
                self.assert_no_cors(headers)
                self.assert_no_cors(request("/admin/imports", "OPTIONS", PREFLIGHT)[2])
                self.assert_no_cors(request("/admin/imports", "GET", ORIGIN)[2])
                self.assert_no_cors(request(route, "POST", ORIGIN)[2])

    def test_artifact_download_headers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reset, key = "2025-06-18", "FFFFFFFD--2-3.xdr.zst"
            data = b"published compressed bytes only"
            published = root / "public"
            target = published / reset / key
            target.parent.mkdir(parents=True)
            target.write_bytes(data)
            catalog = root / "catalog.json"
            catalog.write_text(json.dumps({
                "schema": "stellar-testnet-public-downloads-v1",
                "objects": [{"reset": reset, "key": key, "sha256": sha256(data).hexdigest(),
                             "size_bytes": len(data), "verified": True}],
            }), encoding="utf-8")
            with server(inventory.handler(root / "missing.sqlite3", publication_catalog=catalog,
                                         published_root=published)) as request:
                route = "/api/v1/artifacts/download?reset=" + reset + "&key=" + key
                status, body, headers = request(route, headers={**ORIGIN, "Range": "bytes=0-2"})
                self.assertEqual((status, body), (206, data[:3]))
                self.assert_public(headers)
                for name in ("ETag", "Accept-Ranges", "Content-Range", "Content-Disposition"):
                    self.assertIn(name, headers["Access-Control-Expose-Headers"])
                self.assertEqual(headers["Content-Range"], f"bytes 0-2/{len(data)}")
                status, body, headers = request(route, "HEAD", ORIGIN)
                self.assertEqual((status, body), (200, b""))
                self.assert_public(headers)
                status, _, headers = request(route, headers={**ORIGIN, "Range": "bytes=999-"})
                self.assertEqual(status, 416)
                self.assert_public(headers)

    def test_administrator_wsgi_never_advertises_cors(self):
        with tempfile.TemporaryDirectory() as directory:
            app = admin_auth.create_app({
                admin_auth.DIGEST_ENV: DIGEST,
                admin_auth.ACCOUNTS_ENV: "administrator",
                admin_auth.AUDIT_ENV: Path(directory) / "audit.sqlite3",
            })
            for method in ("GET", "OPTIONS"):
                for credentials in ({}, {"HTTP_AUTHORIZATION": "Bearer " + TOKEN}):
                    response = admin_request(app, REQUEST_METHOD=method,
                                             HTTP_ORIGIN=ORIGIN["Origin"],
                                             HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
                                             **credentials)
                    self.assert_no_cors(response["headers"])
