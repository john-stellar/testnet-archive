"""Regression fixtures for the supported public v1 HTTP contract."""

from contextlib import closing
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from urllib.parse import urlencode

from test_inventory import RESET, batch, listing
from test_source_inventory_api import api, catalog


class PublicAPICompatibilityTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        database = Path(folder.name) / "catalog.sqlite3"
        pages = iter([
            listing(resets=[RESET]),
            listing(objects=[(RESET, batch(2, 3), 10),
                             (RESET, batch(4, 5), 20)]),
        ])
        self.scan = catalog.refresh(database, opener=lambda url: next(pages))
        server = ThreadingHTTPServer(("127.0.0.1", 0), api.handler(database))
        self.port = server.server_port
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)

    def request(self, parameters=None, method="GET", path="/api/v1/source-inventory"):
        if parameters:
            path += "?" + urlencode(parameters)
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=5)) as connection:
            connection.request(method, path)
            response = connection.getresponse()
            raw = response.read()
            return response.status, dict(response.getheaders()), raw

    def page(self, parameters=None):
        status, headers, raw = self.request(parameters)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")
        self.assertEqual(headers["Cache-Control"], "no-store")
        page = json.loads(raw)
        self.assertTrue({"source", "scope", "scan_id", "observed_at",
                         "objects", "next_offset", "next_cursor"} <= page.keys())
        self.assertEqual(page["scan_id"], self.scan["scan_id"])
        self.assertIsInstance(page["source"], str)
        self.assertIsInstance(page["scope"], str)
        self.assertIsInstance(page["observed_at"], str)
        self.assertIsInstance(page["objects"], list)
        return page

    def test_legacy_offset_and_cursor_contracts_coexist(self):
        first = self.page({"reset": RESET, "limit": 1})
        self.assertEqual(first["next_offset"], 1)
        self.assertIsInstance(first["next_cursor"], str)
        legacy = self.page({"reset": RESET, "limit": 1,
                            "offset": first["next_offset"],
                            "scan_id": first["scan_id"]})
        cursor = self.page({"reset": RESET, "limit": 1,
                            "cursor": first["next_cursor"]})
        self.assertEqual(legacy["objects"], cursor["objects"])
        for page in (legacy, cursor):
            self.assertIsNone(page["next_offset"])
            self.assertIsNone(page["next_cursor"])
        records = first["objects"] + legacy["objects"]
        self.assertEqual(len(records), 2)
        self.assertEqual([row["first_ledger"] for row in records], [4, 2])
        for row, first_ledger, size in zip(records, (4, 2), (20, 10)):
            self.assertTrue({"reset_date", "object_key", "relative_key",
                             "first_ledger", "last_ledger", "size_bytes",
                             "compression", "first_seen_at", "last_seen_at",
                             "listed_in_latest_scan"} <= row.keys())
            self.assertEqual(row["reset_date"], RESET)
            self.assertEqual(row["first_ledger"], first_ledger)
            self.assertEqual(row["last_ledger"], first_ledger + 1)
            self.assertEqual(row["size_bytes"], size)
            self.assertIs(row["listed_in_latest_scan"], True)

    def test_existing_method_and_status_contract(self):
        status, headers, body = self.request()
        head_status, head_headers, head_body = self.request(method="HEAD")
        self.assertEqual((status, head_status), (200, 200))
        self.assertEqual(head_body, b"")
        self.assertEqual(head_headers["Content-Length"], headers["Content-Length"])
        self.assertEqual(int(headers["Content-Length"]), len(body))
        self.assertEqual(head_headers["Content-Type"], headers["Content-Type"])
        self.assertEqual(head_headers["Cache-Control"], headers["Cache-Control"])
        self.assertEqual(self.request({"limit": 0})[0], 400)
        self.assertEqual(self.request(path="/api/v1/unknown")[0], 404)
        self.assertEqual(self.request(path="/api/v2/source-inventory")[0], 404)
        status, headers, _ = self.request(method="POST")
        self.assertEqual(status, 405)
        self.assertEqual(headers["Allow"], "GET, HEAD")


if __name__ == "__main__":
    unittest.main()
