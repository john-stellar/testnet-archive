"""Verify the CSP header on public HTTP responses without a live database."""

from contextlib import closing
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from tests.source.test_source_inventory_api import api


ROOT = Path(__file__).resolve().parents[2]
POLICY = "default-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"


def load(relative):
    spec = importlib.util.spec_from_file_location(
        Path(relative).stem.replace("-", "_"), ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PublicSecurityHeadersTest(unittest.TestCase):
    def check_response(self, handler, method, route, expected_status):
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                with closing(HTTPConnection("127.0.0.1", server.server_port,
                                            timeout=5)) as connection:
                    connection.request(method, route)
                    response = connection.getresponse()
                    self.assertEqual(response.status, expected_status)
                    self.assertEqual(response.headers.get_all("Content-Security-Policy"),
                                     [POLICY])
                    response.read()
            finally:
                server.shutdown()
                worker.join()

    def test_inventory_success_and_errors(self):
        with TemporaryDirectory() as directory:
            handler = api.handler(Path(directory) / "unused.sqlite")
            for method, route, status in (
                ("GET", "/api/v1", 200),
                ("HEAD", "/api/v1", 200),
                ("GET", "/api/v1?unexpected=1", 400),
                ("GET", "/api/v1/unknown", 404),
                ("POST", "/api/v1", 405),
            ):
                with self.subTest(method=method, route=route):
                    self.check_response(handler, method, route, status)

    def test_standalone_public_services_and_download_gateway(self):
        for path in ("tools/public/public-ledger-api.py",
                     "tools/public/public-contract-activity-api.py",
                     "tools/archive/archive-statistics-api.py",
                     "tools/asset-activity-api.py"):
            with self.subTest(path=path):
                handler = load(path).handler("")
                self.check_response(handler, "GET", "/unknown", 404)
        gateway = load("api/download.py")
        self.check_response(gateway.handler, "GET", "/api/download", 400)
        self.check_response(gateway.handler, "HEAD", "/api/download", 400)


if __name__ == "__main__":
    unittest.main()
