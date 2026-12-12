import importlib.util
import json
import subprocess
import sys
from email.message import Message
from pathlib import Path
import unittest

SPEC = importlib.util.spec_from_file_location(
    "deployment_smoke", Path(__file__).resolve().parents[2] / "tools/public/deployment_smoke.py"
)
smoke = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(smoke)

SITE = "https://testnet-archive-web.vercel.app"
BODIES = {
    "/": "<title>Stellar Testnet Archive</title>",
    "/app.mjs": "./manifest.mjs",
    "/manifest.mjs": "export async function capture",
    "/style.css": "body { display: block; }",
    "/archive-catalog.json": json.dumps({"schema": "stellar-testnet-archive-catalog-v1"}),
    "/openapi.json": json.dumps({"info": {"title": "Stellar Testnet Archive public API"}}),
}
MEDIA_TYPES = {
    "/": "text/html",
    "/app.mjs": "text/javascript",
    "/manifest.mjs": "application/javascript",
    "/style.css": "text/css",
    "/archive-catalog.json": "application/json",
    "/openapi.json": "application/json",
}


class FakeResponse:
    def __init__(self, url, body, media_type, status=200, final_url=None, cookie=None):
        self.status = status
        self.headers = Message()
        self.headers["Content-Type"] = media_type
        if cookie is not None:
            self.headers["Set-Cookie"] = cookie
        self.url = final_url or url
        self.body = body.encode("utf-8") if isinstance(body, str) else body

    def geturl(self):
        return self.url

    def read(self, limit):
        return self.body[:limit]

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class FakeOpener:
    def __init__(self, overrides=None):
        self.overrides = overrides or {}
        self.requests = []

    def open(self, request, timeout):
        self.requests.append(request)
        self.assertions(request, timeout)
        path = request.full_url.removeprefix(SITE)
        body = BODIES[path]
        media_type = MEDIA_TYPES[path]
        options = self.overrides.get(path, {})
        return FakeResponse(request.full_url, options.get("body", body),
                            options.get("media_type", media_type),
                            options.get("status", 200), options.get("final_url"),
                            options.get("cookie"))

    @staticmethod
    def assertions(request, timeout):
        assert timeout == smoke.TIMEOUT
        headers = {key.lower() for key, _value in request.header_items()}
        assert "cookie" not in headers
        assert "authorization" not in headers


class DeploymentSmokeTests(unittest.TestCase):
    def test_module_cli_starts_without_shadowing_standard_library(self):
        result = subprocess.run(
            [sys.executable, "-m", "tools.public.deployment_smoke", "--help"],
            cwd=Path(__file__).resolve().parents[2],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--deployment-sha", result.stdout)

    def test_approved_production_origins(self):
        self.assertEqual(smoke.site_origin("https://testnet-archive-web.vercel.app/"), SITE)
        self.assertEqual(smoke.site_origin("testnet.wooten.link"), "https://testnet.wooten.link")
        self.assertEqual(smoke.site_origin("testnet-archive-3106nvr6b-wooten.vercel.app"),
                         "https://testnet-archive-3106nvr6b-wooten.vercel.app")

    def test_rejects_unapproved_or_non_origin_urls(self):
        invalid = (
            "http://testnet-archive-web.vercel.app",
            "https://user@testnet-archive-web.vercel.app",
            "https://testnet-archive-web.vercel.app:8443",
            "https://testnet-archive-web.vercel.app/path",
            "https://testnet-archive-web.vercel.app?query=1",
            "https://testnet-archive-web.vercel.app#fragment",
            "https://testnet-archive-web.vercel.app.attacker.example",
            "https://example.com",
        )
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ValueError):
                smoke.site_origin(value)

    def test_validates_full_deployment_sha(self):
        self.assertEqual(smoke.validate_deployment_sha("A" * 40), "a" * 40)
        for value in ("abc", "g" * 40, "a" * 41, ""):
            with self.subTest(value=value), self.assertRaises(ValueError):
                smoke.validate_deployment_sha(value)

    def test_checks_every_asset_and_records_deployment_sha(self):
        opener = FakeOpener()
        report = smoke.smoke(SITE, "a" * 40, opener)
        self.assertTrue(report["ok"])
        self.assertEqual(report["deployment_sha"], "a" * 40)
        self.assertEqual(len(report["checks"]), len(smoke.ASSETS))
        self.assertEqual(len(opener.requests), len(smoke.ASSETS))
        self.assertTrue(all(check["ok"] for check in report["checks"]))

    def test_checks_continue_after_a_failed_asset(self):
        opener = FakeOpener({"/": {"status": 503}})
        report = smoke.smoke(SITE, opener=opener)
        self.assertFalse(report["ok"])
        self.assertEqual(len(report["checks"]), len(smoke.ASSETS))
        self.assertEqual(len(opener.requests), len(smoke.ASSETS))
        self.assertEqual(report["checks"][0]["error"], "HTTP 503")
        self.assertTrue(all(check["ok"] for check in report["checks"][1:]))

    def test_rejects_wrong_mime_content_cookies_and_oversized_responses(self):
        cases = (
            ("/", {"media_type": "text/plain"}, "unexpected content type"),
            ("/app.mjs", {"body": "wrong module"}, "unexpected response content"),
            ("/manifest.mjs", {"cookie": "session=unexpected"}, "unexpected Set-Cookie header"),
            ("/style.css", {"body": b"x" * (smoke.LIMIT + 1)}, "response too large"),
            ("/archive-catalog.json", {"body": '{"schema":"wrong"}'}, "unexpected response content"),
            ("/openapi.json", {"body": '{"info":{"title":"wrong"}}'}, "unexpected response content"),
            ("/app.mjs", {"final_url": SITE + "/login"}, "unexpected redirect"),
        )
        for path, options, expected in cases:
            with self.subTest(path=path, expected=expected):
                report = smoke.smoke(SITE, opener=FakeOpener({path: options}))
                failed = next(check for check in report["checks"] if check["path"] == path)
                self.assertFalse(failed["ok"])
                self.assertEqual(failed["error"], expected)

    def test_redirect_handler_does_not_follow(self):
        handler = smoke.NoRedirectHandler()
        self.assertIsNone(handler.redirect_request(None, None, 302, "Found", {}, SITE + "/login"))


if __name__ == "__main__":
    unittest.main()
