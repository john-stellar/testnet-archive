"""Verify anonymous public reads without any session or API credential."""

import json
from pathlib import Path
import unittest

from tests.public import test_artifact_downloads as artifacts
from tests.public import test_reset_coverage as coverage
from tests.source import test_inventory_api as inventory
from tests.test_inventory import RESET, batch, listing


class AnonymousPublicAccessTest(unittest.TestCase):
    def assert_anonymous(self, response, expected_status):
        status, body, headers = response
        self.assertEqual(status, expected_status)
        self.assertTrue({"set-cookie", "www-authenticate", "proxy-authenticate"}.isdisjoint(
            name.lower() for name in headers))
        return body

    def fixture(self, cls):
        fixture = cls()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        return fixture

    def test_catalog_reads_without_session(self):
        service = self.fixture(inventory.InventoryAPITest)
        key = batch(2, 3)
        service.scan(listing(resets=[RESET]), listing(objects=[(RESET, key, 20)]))
        # Fixture requests create a fresh HTTPConnection with empty headers.
        for _ in range(2):
            discovery = self.assert_anonymous(service.request(route="/api/v1"), 200)
            self.assertEqual(discovery["version"], "v1")
            page = self.assert_anonymous(service.request("?reset=" + RESET), 200)
            self.assertEqual([row["relative_key"] for row in page["objects"]], [key])
            self.assertIsNone(self.assert_anonymous(service.request(method="HEAD"), 200))
        self.assert_anonymous(service.request("?limit=0"), 400)

    def test_coverage_without_session(self):
        service = self.fixture(coverage.ResetCoverageAPITest)
        resets = self.assert_anonymous(service.request("/api/v1/resets"), 200)
        self.assertIn(RESET, [row["reset_date"] for row in resets["resets"]])
        detail = self.assert_anonymous(service.request("/api/v1/coverage/" + RESET), 200)
        self.assertEqual(detail["reset"]["source_ranges"], [[2, 6], [10, 12]])

    def test_download_without_session(self):
        service = self.fixture(artifacts.PublishedArtifactAPITest)
        self.assertEqual(self.assert_anonymous(service.request(), 200), artifacts.BYTES)
        self.assertEqual(self.assert_anonymous(service.request(method="HEAD"), 200), b"")
        self.assertEqual(self.assert_anonymous(
            service.request(headers={"Range": "bytes=0-2"}), 206), artifacts.BYTES[:3])

    def test_openapi_requires_no_credentials(self):
        spec = json.loads((Path(__file__).resolve().parents[2] / "web" / "openapi.json")
                          .read_text(encoding="utf-8"))
        self.assertEqual(spec["security"], [])
        for path, operations in spec["paths"].items():
            for method in ("get", "head"):
                if method in operations:
                    with self.subTest(path=path, method=method):
                        self.assertEqual(operations[method].get("security", spec["security"]), [])


if __name__ == "__main__":
    unittest.main()
