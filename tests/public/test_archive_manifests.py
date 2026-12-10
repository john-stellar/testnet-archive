"""HTTP regressions for machine-readable public archive manifests."""

from contextlib import closing
import hashlib
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from threading import Thread
import unittest
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import public_archive_manifests as manifests
import testnet_backref as backref

spec = importlib.util.spec_from_file_location(
    "source_inventory_manifest_api", ROOT / "tools" / "source-inventory-api.py")
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)

RESET = "2026-08-14"
OLDER = "2026-05-15"
KEY = "FFFFFFFF--0-127/FFFFFFFD--2-63.xdr.zst"


class PublicManifestTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        artifact = self.root / Path(KEY).name
        artifact.write_bytes(b"test bytes")
        self.record = backref.make_manifest(
            artifact, RESET, "s3://aws-public-blockchain/" + api.archive.PREFIX
            + RESET + "/" + KEY, 2, 63)
        self.raw = (json.dumps(self.record, indent=4) + "\n").encode()
        self.sha = hashlib.sha256(self.raw).hexdigest()
        self.path = self.root / (self.sha + ".json")
        self.path.write_bytes(self.raw)
        self.entry = {"reset": RESET, "key": KEY, "sha256": self.sha}
        self.catalog([self.entry])
        self.serve(self.root)

    def catalog(self, entries):
        (self.root / "catalog.json").write_text(json.dumps({
            "schema": manifests.SCHEMA, "manifests": entries,
        }), encoding="utf-8")

    def serve(self, root):
        server = ThreadingHTTPServer(("127.0.0.1", 0), api.handler(
            self.root / "unused.sqlite", manifest_root=root))
        self.port = server.server_port
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def request(self, params=None, method="GET"):
        path = manifests.ROUTE
        if params is not None:
            path += "?" + (params if isinstance(params, str) else urlencode(params))
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=5)) as connection:
            connection.request(method, path)
            response = connection.getresponse()
            return response.status, response.read(), dict(response.getheaders())

    def test_original_bytes_and_head(self):
        status, body, headers = self.request(self.entry)
        self.assertEqual((status, body), (200, self.raw))
        self.assertEqual(headers["ETag"], '"' + self.sha + '"')
        self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")
        self.assertEqual(headers["Content-Length"], str(len(self.raw)))
        self.assertEqual(headers["Cache-Control"], "no-store")
        status, body, head = self.request(self.entry, "HEAD")
        self.assertEqual((status, body), (200, b""))
        self.assertEqual(head["ETag"], headers["ETag"])
        self.assertEqual(head["Content-Length"], headers["Content-Length"])
        self.assertEqual(self.request(self.entry, "POST")[0], 405)
        self.assertFalse((self.root / "unused.sqlite").exists())

    def test_listing_filters_and_catalog_pinned_pagination(self):
        older = dict(self.entry, reset=OLDER, sha256="a" * 64)
        self.catalog([self.entry, older])
        status, body, _ = self.request({"limit": 1})
        self.assertEqual(status, 200)
        first = json.loads(body)
        self.assertEqual(first["manifests"], [older])
        second = {"offset": first["next_offset"], "catalog_sha256": first["catalog_sha256"]}
        self.assertEqual(json.loads(self.request(second)[1])["manifests"], [self.entry])
        self.assertEqual(json.loads(self.request({"reset": RESET, "key": KEY})[1])["manifests"],
                         [self.entry])
        self.catalog([self.entry])
        self.assertEqual(self.request(second)[0], 409)
        self.assertEqual(self.request({"offset": 1})[0], 400)

    def test_unpublished_and_invalid_queries(self):
        for query in [dict(self.entry, reset=OLDER), dict(self.entry, sha256="b" * 64)]:
            self.assertEqual(self.request(query)[0], 404)
        for query in [dict(self.entry, key="../" + KEY), dict(self.entry, reset="2026-02-30"),
                      dict(self.entry, sha256="A" * 64), {"sha256": self.sha},
                      {"key": KEY}, "reset=" + RESET + "&reset=" + RESET,
                      {"limit": 0}, {"unknown": "1"}]:
            self.assertEqual(self.request(query)[0], 400, query)

    def test_corruption_and_wrong_identity_fail_closed(self):
        self.path.write_bytes(self.raw + b" ")
        self.assertEqual(self.request(self.entry)[0], 503)
        wrong = dict(self.entry, reset=OLDER)
        self.catalog([wrong])
        self.path.write_bytes(self.raw)
        self.assertEqual(self.request(wrong)[0], 503)
        self.catalog([self.entry, self.entry])
        self.assertEqual(self.request()[0], 503)

    def test_missing_and_symlink_files_fail_closed(self):
        self.path.unlink()
        self.assertEqual(self.request(self.entry)[0], 503)
        other = self.root / "other.json"
        other.write_bytes(self.raw)
        self.path.symlink_to(other)
        self.assertEqual(self.request(self.entry)[0], 503)

    def test_disabled(self):
        self.serve(None)
        self.assertEqual(self.request(self.entry)[0], 503)


if __name__ == "__main__":
    unittest.main()
