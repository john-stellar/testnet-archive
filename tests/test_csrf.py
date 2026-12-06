"""Exercise CSRF checks against synthetic WSGI requests, without a network."""
import io
import sys
import unittest
from pathlib import Path
from wsgiref.util import setup_testing_defaults
from wsgiref.validate import validator

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from csrf import protect_csrf, validate_origin

ORIGIN = "https://admin.example.test"


class CSRFTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.app = protect_csrf(self.handler, ORIGIN)

    def handler(self, environ, start_response):
        self.calls.append(environ["REQUEST_METHOD"])
        start_response("200 OK", [("Content-Type", "text/plain")])
        return [b"ok"]

    def request(self, app=None, **headers):
        environ = {}
        setup_testing_defaults(environ)
        environ.update({"REQUEST_METHOD": "POST", "wsgi.url_scheme": "https",
                        "wsgi.input": io.BytesIO()})
        environ.update(headers)
        response = {}
        def start_response(status, headers, exc_info=None):
            response.update(status=status, headers=dict(headers))
            return lambda data: None
        result = validator(app or self.app)(environ, start_response)
        try:
            response["body"] = b"".join(result)
        finally:
            result.close()
        return response

    def test_read_only_methods_are_unchanged(self):
        for method in ("GET", "HEAD"):
            self.assertEqual(self.request(REQUEST_METHOD=method)["status"], "200 OK")
        self.assertEqual(self.calls, ["GET", "HEAD"])

    def test_same_origin_custom_header_required_on_every_unsafe_method(self):
        for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"):
            with self.subTest(method=method):
                response = self.request(REQUEST_METHOD=method, HTTP_ORIGIN=ORIGIN,
                                        HTTP_COOKIE="session=synthetic",
                                        HTTP_SEC_FETCH_SITE="same-origin",
                                        HTTP_X_CSRF_PROTECTION="1")
                self.assertEqual(response["status"], "200 OK")
                response = self.request(REQUEST_METHOD=method, HTTP_ORIGIN=ORIGIN,
                                        HTTP_COOKIE="session=synthetic")
                self.assertEqual(response["status"], "403 Forbidden")
                self.assertEqual(response["headers"]["Cache-Control"], "no-store")
        self.assertEqual(len(self.calls), 6)

    def test_cross_site_opaque_spoofed_or_missing_origin_never_reaches_handler(self):
        for origin in ("null", "", "https://evil.example.test", ORIGIN + ".evil.test",
                       ORIGIN + ":444", "http://admin.example.test",
                       ORIGIN + ", " + ORIGIN, ORIGIN + "/", ORIGIN + " "):
            with self.subTest(origin=origin):
                self.assertEqual(self.request(HTTP_ORIGIN=origin,
                                             HTTP_X_CSRF_PROTECTION="1")["status"],
                                 "403 Forbidden")
        self.assertEqual(self.request(HTTP_X_CSRF_PROTECTION="1")["status"], "403 Forbidden")
        self.assertEqual(self.request(HTTP_ORIGIN=ORIGIN, HTTP_X_CSRF_PROTECTION="1, 1")["status"],
                         "403 Forbidden")
        self.assertEqual(self.request(HTTP_ORIGIN=ORIGIN, HTTP_X_CSRF_PROTECTION="1",
                                     HTTP_SEC_FETCH_SITE="cross-site")["status"], "403 Forbidden")
        self.assertEqual(self.request(HTTP_ORIGIN=ORIGIN, HTTP_X_CSRF_PROTECTION="1",
                                     **{"wsgi.url_scheme": "http", "HTTP_X_FORWARDED_PROTO": "https"})["status"],
                         "403 Forbidden")
        self.assertFalse(self.calls)

    def test_missing_configuration_and_untrusted_identity_fail_closed(self):
        app = protect_csrf(self.handler)
        self.assertEqual(self.request(app, HTTP_ORIGIN=ORIGIN,
                                     HTTP_X_CSRF_PROTECTION="1")["status"], "403 Forbidden")
        self.assertEqual(self.request(app, AUTH_TYPE="Bearer", REMOTE_USER="administrator")["status"],
                         "403 Forbidden")
        self.assertFalse(self.calls)

    def test_verified_non_browser_bearer_exemption_is_explicit(self):
        app = protect_csrf(self.handler, ORIGIN, allow_verified_bearer=True)
        identity = {"AUTH_TYPE": "Bearer", "REMOTE_USER": "administrator"}
        self.assertEqual(self.request(app, **identity)["status"], "200 OK")
        for headers in ({"HTTP_COOKIE": "session=synthetic"}, {"HTTP_ORIGIN": "null"},
                        {"HTTP_SEC_FETCH_SITE": "cross-site"}, {"HTTP_REFERER": "https://evil.test/"}):
            self.assertEqual(self.request(app, **identity, **headers)["status"], "403 Forbidden")
        self.assertEqual(self.request(app, HTTP_AUTHORIZATION="Bearer synthetic")["status"],
                         "403 Forbidden")
        self.assertEqual(self.calls, ["POST"])

    def test_validate_origin(self):
        for valid in (ORIGIN, ORIGIN + ":8443", "https://[::1]:8443"):
            self.assertEqual(validate_origin(valid), valid)
        self.assertIsNone(validate_origin(None))
        for invalid in ("", "null", "*", "http://admin.example.test", ORIGIN + "/",
                        ORIGIN + ":443", ORIGIN + ":0", ORIGIN + ":99999", ORIGIN + "?",
                        ORIGIN + "#", "https://user@admin.example.test", "https://*.example.test",
                        "https://ADMIN.example.test", ORIGIN + "\n", 123):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_origin(invalid)
