"""Integration tests for published, exact-byte artifact HTTP downloads."""

from contextlib import closing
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
spec = importlib.util.spec_from_file_location(
    "source_inventory_api_artifacts", ROOT / "tools" / "source-inventory-api.py"
)
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)

RESET = "2025-06-18"
KEY = "FFFFFFFD--2-3.xdr.zst"
BYTES = b"published compressed bytes only"
ROUTE = "/api/v1/artifacts/download?reset=" + RESET + "&key=" + KEY


class PublishedArtifactAPITest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "public"
        target = self.root / RESET / KEY
        target.parent.mkdir(parents=True)
        target.write_bytes(BYTES)
        self.target = target
        self.catalog = Path(tmp.name) / "published.json"
        self.entries = [{
            "reset": RESET, "key": KEY, "sha256": sha256(BYTES).hexdigest(),
            "size_bytes": len(BYTES), "verified": True,
        }]
        self.publish()
        self.serve(self.catalog, self.root)

    def publish(self):
        self.catalog.write_text(json.dumps({
            "schema": "stellar-testnet-public-downloads-v1",
            "objects": self.entries,
        }), encoding="utf-8")

    def serve(self, catalog, root):
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            api.handler(Path("/not-an-inventory.sqlite3"),
                        publication_catalog=catalog, published_root=root)
        )
        self.port = server.server_port
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)

    def request(self, path=ROUTE, method="GET", headers=None):
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=5)) as conn:
            conn.request(method, path, headers=headers or {})
            res = conn.getresponse()
            return res.status, res.read(), dict(res.getheaders())

    def test_full_and_head_download(self):
        before = self.target.read_bytes()
        status, body, headers = self.request()
        self.assertEqual((status, body), (200, BYTES))
        self.assertEqual(headers["Content-Type"], "application/zstd")
        self.assertEqual(headers["Content-Length"], str(len(BYTES)))
        self.assertEqual(headers["Accept-Ranges"], "bytes")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertIn(sha256(BYTES).hexdigest(), headers["ETag"])
        self.assertEqual(self.request(method="HEAD")[:2], (200, b""))
        self.assertEqual(self.target.read_bytes(), before)

    def test_ranges(self):
        for header, expected, selected in (
            ("bytes=0-8", 206, BYTES[:9]),
            ("bytes=10-", 206, BYTES[10:]),
            ("bytes=-5", 206, BYTES[-5:]),
        ):
            with self.subTest(header=header):
                status, body, headers = self.request(headers={"Range": header})
                self.assertEqual((status, body), (expected, selected))
                self.assertEqual(int(headers["Content-Length"]), len(selected))
                self.assertIn("/", headers["Content-Range"])
        for header in ("bytes=999-", "bytes=-0", "bytes=1-0",
                       "bytes=0-1,4-6", "items=0-1"):
            self.assertEqual(self.request(headers={"Range": header})[0], 416)

    def test_strict_reset_key_and_read_only_methods(self):
        for path in (
            "/api/v1/artifacts/download",
            ROUTE + "&key=" + KEY,
            ROUTE + "&other=1",
            ROUTE.replace(RESET, "2025-02-30"),
            ROUTE.replace(KEY, "../" + KEY),
            ROUTE.replace(KEY, KEY.replace("FFFFFFFD", "FFFFFFFE")),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.request(path)[0], 400)
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            self.assertEqual(self.request(method=method)[0], 405)

    def test_no_unpublished_private_or_changed_bytes(self):
        self.entries = []
        self.publish()
        self.assertEqual(self.request()[0], 404)
        self.entries = [{
            "reset": RESET, "key": KEY, "sha256": sha256(BYTES).hexdigest(),
            "size_bytes": len(BYTES), "verified": True,
        }]
        self.publish()
        self.target.write_bytes(b"x" * len(BYTES))
        self.assertEqual(self.request()[0], 503)
        self.assertEqual(self.request(method="HEAD")[:2], (503, b""))

    def test_download_budget_charges_full_artifact_for_ranges_and_head(self):
        from download_budget import DownloadBudget
        budget = DownloadBudget(bytes_per_window=len(BYTES), clock=lambda: 0)
        with patch("public_artifact_downloads.DOWNLOAD_BUDGET", budget):
            self.assertEqual(self.request(headers={"Range": "bytes=0-0"})[:2],
                             (206, BYTES[:1]))
            status, body, headers = self.request(method="HEAD")
            self.assertEqual((status, body), (429, b""))
            self.assertIn("Retry-After", headers)
            self.assertEqual(headers["Cache-Control"], "no-store")

    def test_download_slot_released_after_failure(self):
        from download_budget import DownloadBudget
        budget = DownloadBudget(active=1, clock=lambda: 0)
        with patch("public_artifact_downloads.DOWNLOAD_BUDGET", budget):
            self.assertTrue(budget.acquire())
            try:
                self.assertEqual(self.request()[0], 429)
            finally:
                budget.release()
            self.assertEqual(self.request(ROUTE + "&extra=1")[0], 400)
            self.assertEqual(self.request()[0], 200)

    def test_publication_conflicts_and_configuration(self):
        self.entries.append(dict(self.entries[0]))
        self.publish()
        self.assertEqual(self.request()[0], 503)
        self.entries = [dict(self.entries[0], verified=False)]
        self.publish()
        self.assertEqual(self.request()[0], 503)
        self.entries = []
        self.publish()
        self.assertEqual(self.request()[0], 404)
        self.catalog.write_text('{"schema":"x","schema":"y","objects":[]}')
        self.assertEqual(self.request()[0], 503)
        self.assertEqual(self.request("/api/v1/not-found")[0], 404)


if __name__ == "__main__":
    unittest.main()
