"""Public HTML record discovery and response contract."""

from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from tests.source.test_inventory_api import api

RECORD = {
    "reset_date": "2025-01-02", "ledger_sequence": 12, "transaction_index": 3,
    "operation_index": 4, "transaction_hash": "<untrusted>",
    "operation_type": 1, "result_code": None,
}


class RecordPageTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0), api.handler(Path(folder.name) / "catalog.sqlite3",
                                        operations_enabled=True))
        self.port = server.server_port
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)

    def request(self, path, method="GET"):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path)
            response = conn.getresponse()
            return response.status, response.read(), dict(response.getheaders())
        finally:
            conn.close()

    def test_discovery_and_bounded_pagination(self):
        status, body, headers = self.request("/records")
        self.assertEqual(status, 200)
        self.assertIn(b'href="/records/ledgers"', body)
        self.assertIn(b'href="/records/transactions"', body)
        self.assertIn(b'href="/records/operations"', body)
        self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        with patch.object(api, "transaction_response", return_value=(200, {
            "scope": "Imported records only", "transactions": [RECORD],
            "next_cursor": "opaque"
        })) as reader:
            status, body, _ = self.request("/records/transactions?reset=2025-01-02")
            self.assertEqual(status, 200)
            self.assertIn(b'/records/transactions/2025-01-02/12/3', body)
            self.assertIn(b'reset=2025-01-02&amp;cursor=opaque', body)
            self.assertNotIn(b"<script", body)
            reader.assert_called_once_with(None, "/api/v1/transactions",
                                           "reset=2025-01-02&limit=25")

    def test_detail_html_and_head(self):
        with patch.object(api, "read_operation_endpoint", return_value=(200, {
            "scope": "<scope>", "operation": RECORD
        })):
            path = "/records/operations/2025-01-02/12/3/4"
            status, body, headers = self.request(path)
            self.assertEqual(status, 200)
            self.assertIn(b"Operation 2025-01-02 / 12 / 3 / 4", body)
            self.assertIn(b"&lt;scope&gt;", body)
            self.assertIn(b"&lt;untrusted&gt;", body)
            self.assertNotIn(b"<untrusted>", body)
            self.assertIn(b'/records/transactions/2025-01-02/12/3', body)
            self.assertIn(b'/records/ledgers/2025-01-02/12', body)
            self.assertEqual(int(headers["Content-Length"]), len(body))
            head_status, head_body, head_headers = self.request(path, "HEAD")
            self.assertEqual((head_status, head_body), (200, b""))
            self.assertEqual(head_headers["Content-Length"], headers["Content-Length"])

    def test_missing_unavailable_and_invalid(self):
        with patch.object(api, "read_ledgers", return_value=(404, {"error": "private"})):
            status, body, _ = self.request("/records/ledgers/2025-01-02/12")
            self.assertEqual(status, 404)
            self.assertIn(b"does not establish", body)
            self.assertNotIn(b"private", body)
        self.assertEqual(self.request("/records/transactions")[0], 503)
        self.assertEqual(self.request("/records/transactions?limit=100")[0], 400)
        self.assertEqual(self.request("/records/transactions/not-a-reset/12/3")[0], 400)
        self.assertEqual(self.request("/records/transactions/2025-01-02/12/3?reset=x")[0], 400)
        self.assertEqual(self.request("/records/admin")[0], 404)
        self.assertEqual(self.request("/records", "POST")[0], 405)


if __name__ == "__main__":
    unittest.main()
