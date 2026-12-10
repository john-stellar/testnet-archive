"""Exercise administrator authentication through the actual WSGI boundary."""
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from wsgiref.util import setup_testing_defaults
from wsgiref.validate import validator

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import admin_auth

# Synthetic credentials only. No production configuration or network access.
TOKEN = "ab" * 32
DIGEST = hashlib.sha256(TOKEN.encode("ascii")).hexdigest()


def request(app, **overrides):
    environ = {}
    setup_testing_defaults(environ)
    environ.update({"PATH_INFO": "/admin/whoami", "REQUEST_METHOD": "GET",
                    "wsgi.url_scheme": "https", "wsgi.input": io.BytesIO()})
    environ.update(overrides)
    response = {}

    def start_response(status, headers, exc_info=None):
        response.update(status=status, headers=dict(headers))
        return lambda data: None

    result = validator(app)(environ, start_response)
    try:
        response["body"] = b"".join(result)
    finally:
        result.close()
    return response


class AdminAuthenticationTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.audit_path = Path(folder.name) / "audit.sqlite3"
        self.settings = {admin_auth.DIGEST_ENV: DIGEST, admin_auth.ACCOUNTS_ENV: "administrator", admin_auth.AUDIT_ENV: self.audit_path}
        self.app = admin_auth.create_app(self.settings)

    def test_config_missing_or_invalid_fails_closed(self):
        for value in (None, "", "wrong", "G" * 64, "A" * 64, 123, DIGEST + "\n"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                admin_auth.create_app({admin_auth.DIGEST_ENV: value})
        with self.assertRaises(ValueError):
            admin_auth.create_app({})

    def test_valid_credential_authenticates_without_returning_it(self):
        for scheme in ("Bearer", "bearer"):
            response = request(self.app, HTTP_AUTHORIZATION=scheme + " " + TOKEN)
            self.assertEqual(response["status"], "200 OK")
            self.assertEqual(json.loads(response["body"]),
                             {"authenticated": True, "principal": "administrator"})
            self.assertEqual(response["headers"]["Cache-Control"], "no-store")
            self.assertNotIn(TOKEN.encode(), response["body"])
            self.assertNotIn(DIGEST.encode(), response["body"])

    def test_missing_wrong_and_ambiguous_credentials_rejected(self):
        for header in ("", "Basic " + TOKEN, "Bearer " + "cd" * 32,
                       "Bearer " + TOKEN + " ", "Bearer  " + TOKEN,
                       "Bearer " + TOKEN + ", Bearer " + TOKEN,
                       "Bearer " + TOKEN[:-1], "Bearer " + TOKEN.upper(),
                       "Bearer " + TOKEN + "\n"):
            with self.subTest(header=header):
                response = request(self.app, HTTP_AUTHORIZATION=header)
                self.assertEqual(response["status"], "401 Unauthorized")
                self.assertEqual(response["headers"]["WWW-Authenticate"],
                                 'Bearer realm="archive-admin"')
                self.assertEqual(response["headers"]["Cache-Control"], "no-store")
        response = request(self.app, HTTP_COOKIE="token=" + TOKEN,
                           REMOTE_USER="administrator", HTTP_X_REMOTE_USER="administrator")
        self.assertEqual(response["status"], "401 Unauthorized")

    def test_no_query_credentials_or_insecure_transport(self):
        self.assertEqual(request(self.app, QUERY_STRING="token=" + TOKEN)["status"],
                         "400 Bad Request")
        response = request(self.app, HTTP_AUTHORIZATION="Bearer " + TOKEN,
                           **{"wsgi.url_scheme": "http", "HTTP_X_FORWARDED_PROTO": "https"})
        self.assertEqual(response["status"], "403 Forbidden")

    def test_gate_applies_before_every_route_and_method(self):
        self.assertEqual(request(self.app, PATH_INFO="/admin/future")["status"],
                         "401 Unauthorized")
        self.assertEqual(request(self.app, REQUEST_METHOD="POST")["status"],
                         "401 Unauthorized")
        auth = {"HTTP_AUTHORIZATION": "Bearer " + TOKEN}
        self.assertEqual(request(self.app, PATH_INFO="/admin/future", **auth)["status"],
                         "404 Not Found")
        response = request(self.app, REQUEST_METHOD="POST", **auth)
        self.assertEqual(response["status"], "405 Method Not Allowed")
        self.assertEqual(response["headers"]["Allow"], "GET")

    def test_public_namespace_never_enters_privileged_middleware(self):
        paths = ("/", "/api/v1/source-inventory", "/api/v1/resets",
                 "/api/v1/coverage", "/administrator", "/admin-other",
                 "/%61dmin/imports")
        with patch.object(admin_auth.AuditLog, "request",
                          side_effect=AssertionError("privileged audit reached")):
            for path in paths:
                for method in ("GET", "HEAD", "POST", "DELETE"):
                    for credentials in ({}, {"HTTP_AUTHORIZATION": "Bearer " + TOKEN}):
                        with self.subTest(path=path, method=method, auth=bool(credentials)):
                            response = request(self.app, PATH_INFO=path,
                                               REQUEST_METHOD=method, **credentials)
                            self.assertEqual(response["status"], "404 Not Found")
                            self.assertNotIn("WWW-Authenticate", response["headers"])
                            self.assertEqual(response["headers"]["Cache-Control"], "no-store")
        self.assertEqual(request(self.app, PATH_INFO="/admin/imports")["status"],
                         "401 Unauthorized")

    def test_wrapped_handler_receives_only_verified_identity_and_no_cache(self):
        calls = []

        def handler(environ, start_response):
            calls.append(environ)
            start_response("200 OK", [("Content-Type", "text/plain"),
                                      ("Cache-Control", "public, max-age=60")])
            return [b"ok"]

        app = admin_auth.protect_admin(handler, DIGEST, audit=admin_auth.AuditLog(self.audit_path))
        self.assertEqual(request(app)["status"], "401 Unauthorized")
        self.assertFalse(calls)
        response = request(app, HTTP_AUTHORIZATION="Bearer " + TOKEN,
                           REMOTE_USER="spoofed", AUTH_TYPE="spoofed")
        self.assertEqual(calls[0]["REMOTE_USER"], "administrator")
        self.assertEqual(calls[0]["AUTH_TYPE"], "Bearer")
        self.assertNotIn("HTTP_AUTHORIZATION", calls[0])
        self.assertEqual(response["headers"]["Cache-Control"], "no-store")

    def test_rotation_rejects_old_token(self):
        new_token = "cd" * 32
        new_digest = hashlib.sha256(new_token.encode("ascii")).hexdigest()
        app = admin_auth.create_app({**self.settings, admin_auth.DIGEST_ENV: new_digest})
        self.assertEqual(request(app, HTTP_AUTHORIZATION="Bearer " + TOKEN)["status"],
                         "401 Unauthorized")
        self.assertEqual(request(app, HTTP_AUTHORIZATION="Bearer " + new_token)["status"],
                         "200 OK")

    def test_csrf_is_enforced_inside_authentication_boundary(self):
        origin = "https://admin.example.test"
        calls = []

        def handler(environ, start_response):
            calls.append(environ["REMOTE_USER"])
            start_response("200 OK", [("Content-Type", "text/plain")])
            return [b"ok"]

        app = admin_auth.protect_admin(handler, DIGEST, trusted_origin=origin, audit=admin_auth.AuditLog(self.audit_path))
        auth = {"HTTP_AUTHORIZATION": "Bearer " + TOKEN, "REQUEST_METHOD": "POST"}
        self.assertEqual(request(app, REQUEST_METHOD="POST", REMOTE_USER="administrator",
                                 AUTH_TYPE="Bearer")["status"], "401 Unauthorized")
        self.assertEqual(request(app, **auth, HTTP_ORIGIN="https://evil.test",
                                 HTTP_X_CSRF_PROTECTION="1")["status"], "403 Forbidden")
        self.assertEqual(request(app, **auth, HTTP_COOKIE="session=synthetic")["status"],
                         "403 Forbidden")
        self.assertEqual(request(app, **auth, HTTP_ORIGIN=origin)["status"], "403 Forbidden")
        self.assertEqual(calls, [])
        self.assertEqual(request(app, **auth, HTTP_ORIGIN=origin,
                                 HTTP_X_CSRF_PROTECTION="1")["status"], "200 OK")
        self.assertEqual(request(app, **auth)["status"], "200 OK")
        self.assertEqual(calls, ["administrator", "administrator"])

        configured = admin_auth.create_app({**self.settings, admin_auth.DIGEST_ENV: DIGEST,
                                            admin_auth.ACCOUNTS_ENV: "administrator",
                                            admin_auth.ORIGIN_ENV: origin})
        self.assertEqual(request(configured, **auth, HTTP_ORIGIN=origin)["status"],
                         "403 Forbidden")
        self.assertEqual(request(configured, **auth, HTTP_ORIGIN=origin,
                                 HTTP_X_CSRF_PROTECTION="1")["status"], "405 Method Not Allowed")
        denied = admin_auth.create_app({**self.settings, admin_auth.DIGEST_ENV: DIGEST,
                                        admin_auth.ACCOUNTS_ENV: "other-account",
                                        admin_auth.ORIGIN_ENV: origin})
        self.assertEqual(request(denied, **auth, HTTP_ORIGIN=origin,
                                 HTTP_X_CSRF_PROTECTION="1")["status"], "403 Forbidden")
        with self.assertRaises(ValueError):
            admin_auth.create_app({**self.settings, admin_auth.DIGEST_ENV: DIGEST,
                                   admin_auth.ORIGIN_ENV: "*"})
