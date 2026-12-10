"""Offline regressions for permanent retained archive download redirects."""

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("retained_download", ROOT / "api" / "download.py")
gateway = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gateway)

RESET = "2025-06-18"
OTHER = "2025-08-14"
KEY = "FFFFFFFD--2-3.xdr.zst"
PARTITIONED = "FFFFFFFF--0-63/FFFFFFFD--2-3.xdr.zstd"
ORIGIN = "https://published-archive.example.test"
SHA = "a1" * 32


def record(reset=RESET, key=KEY, **changes):
    result = {"reset": reset, "key": key, "sha256": SHA,
              "size_bytes": 12, "verified": True}
    result.update(changes)
    return result


class PermanentDownloadTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "catalog.json"
        self.publish([])

    def publish(self, objects):
        self.path.write_text(json.dumps({"schema": gateway.SCHEMA, "objects": objects}),
                             encoding="utf-8")

    def request(self, reset=RESET, key=KEY, origin=ORIGIN):
        return gateway.handle_download(urlencode({"reset": reset, "key": key}),
                                       path=self.path, origin=origin)

    def test_redirects_only_to_exact_retained_identity(self):
        self.publish([record(), record(reset=OTHER, key=PARTITIONED)])
        status, headers, body = self.request()
        self.assertEqual((status, body), (307, b""))
        self.assertEqual(headers["Location"], ORIGIN + "/" + RESET + "/" + KEY)
        self.assertEqual(headers["Cache-Control"], "no-store")
        status, headers, _ = self.request(OTHER, PARTITIONED)
        self.assertEqual(status, 307)
        self.assertEqual(headers["Location"], ORIGIN + "/" + OTHER + "/" + PARTITIONED)
        self.assertEqual(self.request(OTHER, KEY)[0], 404)
        self.assertEqual(self.request(RESET, PARTITIONED)[0], 404)

    def test_missing_and_unconfigured_catalog_fail_closed(self):
        self.assertEqual(self.request()[0], 404)
        self.path.unlink()
        self.assertEqual(self.request()[0], 503)
        self.publish([record()])
        self.assertEqual(self.request(origin=None)[0], 503)

    def test_malformed_reference_never_redirects(self):
        invalid = [
            "", "reset=" + RESET, "key=" + KEY, "reset=" + RESET + "&reset=" + OTHER +
            "&key=" + KEY, "reset=" + RESET + "&key=" + KEY + "&key=" + KEY,
            "reset=" + RESET + "&key=../x", "reset=2025-02-30&key=" + KEY,
            "reset=" + RESET + "&key=FFFFFFFD--02-3.xdr.zst",
            "reset=" + RESET + "&key=" + KEY + "&dest=https%3A%2F%2Fevil.test",
        ]
        for query in invalid:
            with self.subTest(query=query):
                self.assertEqual(gateway.handle_download(query, path=self.path,
                                                          origin=ORIGIN)[0], 400)

    def test_unverified_or_conflicting_published_entries_fail_closed(self):
        for entries in ([record(verified=False)], [record(sha256="not-a-digest")],
                        [record(size_bytes=0)], [record(), record()]):
            with self.subTest(entries=entries):
                self.publish(entries)
                self.assertEqual(self.request()[0], 503)
        self.publish([record()])
        for origin in (None, "http://published.example.test", "https://user:pass@example.test",
                       "https://aws-public-blockchain.s3.amazonaws.com",
                       "https://published.example.test/some/path",
                       "https://published.example.test/?token=secret"):
            with self.subTest(origin=origin):
                self.assertEqual(self.request(origin=origin)[0], 503)

    def test_invalid_catalog_and_missing_publication_origin(self):
        self.publish([record()])
        self.assertEqual(self.request(origin=None)[0], 503)
        self.path.write_text('{"schema":"x","objects":[]}', encoding="utf-8")
        self.assertEqual(self.request()[0], 503)
        self.path.write_text('{"schema":"x","schema":"x"}', encoding="utf-8")
        self.assertEqual(self.request()[0], 503)
        self.path.write_text("{", encoding="utf-8")
        self.assertEqual(self.request()[0], 503)

    def test_redirect_budget_denies_excess_requests(self):
        from download_budget import DownloadBudget
        self.publish([record()])
        with patch.object(gateway, "DOWNLOAD_BUDGET",
                          DownloadBudget(requests=1, clock=lambda: 0)):
            self.assertEqual(self.request()[0], 307)
            status, headers, body = self.request()
            self.assertEqual(status, 429)
            self.assertIn("Retry-After", headers)
            self.assertNotIn("Location", headers)
            self.assertEqual(headers["Cache-Control"], "no-store")

    def test_browser_reference_keeps_source_and_retained_links_separate(self):
        html = (ROOT / "web" / "downloads.html").read_text(encoding="utf-8")
        script = (ROOT / "web" / "download-page.mjs").read_text(encoding="utf-8")
        module = (ROOT / "web" / "downloads.mjs").read_text(encoding="utf-8")
        self.assertIn('id="retained-download"', html)
        self.assertIn('id="source-download"', html)
        self.assertIn("retainedDownloadHref(", script)
        self.assertIn('url.pathname = "/api/download"', module)


if __name__ == "__main__":
    unittest.main()
