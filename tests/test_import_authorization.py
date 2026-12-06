"""Exercise the actual administrator factory with a side-effecting import handler."""
import hashlib
import io
import unittest
import tempfile
from pathlib import Path
from wsgiref.util import setup_testing_defaults
from wsgiref.validate import validator

from tools.admin_auth import ACCOUNTS_ENV, AUDIT_ENV, DIGEST_ENV, create_app

TOKEN = "ab" * 32
DIGEST = hashlib.sha256(TOKEN.encode("ascii")).hexdigest()
AUTH = {"HTTP_AUTHORIZATION": "Bearer " + TOKEN}


class ImportAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.audit_path = Path(folder.name) / "audit.sqlite3"

    def handler(self, environ, start_response):
        self.calls.append((environ["REQUEST_METHOD"], environ["PATH_INFO"],
                           environ["REMOTE_USER"], "HTTP_AUTHORIZATION" in environ))
        start_response("200 OK", [("Content-Type", "text/plain"),
                                  ("Cache-Control", "public")])
        return [b"import response"]

    def app(self, accounts="administrator"):
        return create_app({DIGEST_ENV: DIGEST, ACCOUNTS_ENV: accounts, AUDIT_ENV: self.audit_path},
                          import_application=self.handler)

    def request(self, app, path="/admin/imports", method="POST", **overrides):
        environ = {}
        setup_testing_defaults(environ)
        environ.update(PATH_INFO=path, REQUEST_METHOD=method, QUERY_STRING="",
                       **{"wsgi.url_scheme": "https", "wsgi.input": io.BytesIO()})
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

    def test_all_methods_and_paths_reject_untrusted_or_unlisted_identity(self):
        for path in ("/admin/imports", "/admin/imports/jobs", "/admin/imports/jobs/1/cancel"):
            for method in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
                with self.subTest(path=path, method=method):
                    for credentials in ({}, {"HTTP_AUTHORIZATION": "Bearer " + "cd" * 32},
                                        {"REMOTE_USER": "administrator", "HTTP_X_ADMIN": "true"}):
                        self.assertEqual(self.request(self.app(), path, method, **credentials)["status"],
                                         "401 Unauthorized")
                    for accounts in (None, "", "different-account"):
                        response = self.request(self.app(accounts), path, method, **AUTH,
                                                REMOTE_USER="different-account")
                        self.assertEqual(response["status"], "403 Forbidden")
                        self.assertEqual(response["headers"]["Cache-Control"], "no-store")
        self.assertEqual(self.calls, [])

    def test_authorized_dispatch_and_no_credential_leak(self):
        for path, method in (("/admin/imports", "POST"), ("/admin/imports/jobs", "GET"),
                             ("/admin/imports/jobs/1/cancel", "DELETE")):
            response = self.request(self.app(), path, method, **AUTH, REMOTE_USER="spoofed")
            self.assertEqual(response["status"], "200 OK")
            self.assertEqual(response["headers"]["Cache-Control"], "no-store")
            self.assertEqual(self.calls[-1], (method, path, "administrator", False))
        self.assertEqual(len(self.calls), 3)

    def test_insecure_and_query_requests_never_dispatch(self):
        self.assertEqual(self.request(self.app(), **AUTH, **{"wsgi.url_scheme": "http"})["status"],
                         "403 Forbidden")
        self.assertEqual(self.request(self.app(), **AUTH, QUERY_STRING="token=bad")["status"],
                         "400 Bad Request")
        self.assertEqual(self.calls, [])

    def test_unmounted_or_outside_namespace_not_dispatched(self):
        self.assertEqual(self.request(self.app(), "/admin/imports-other", **AUTH)["status"],
                         "404 Not Found")
        self.assertEqual(self.request(create_app({DIGEST_ENV: DIGEST,
                                                 ACCOUNTS_ENV: "administrator", AUDIT_ENV: self.audit_path}), **AUTH)["status"],
                         "405 Method Not Allowed")
        self.assertEqual(self.request(create_app({DIGEST_ENV: DIGEST,
                                                 ACCOUNTS_ENV: "administrator", AUDIT_ENV: self.audit_path}),
                                      "/admin/imports/jobs", **AUTH)["status"],
                         "404 Not Found")
        self.assertEqual(self.calls, [])

    def test_identity_endpoint_requires_explicit_allowlist(self):
        self.assertEqual(self.request(self.app(None), "/admin/whoami", "GET", **AUTH)["status"],
                         "403 Forbidden")
        self.assertEqual(self.request(self.app(), "/admin/whoami", "GET", **AUTH)["status"],
                         "200 OK")

    def test_invalid_configuration_rejected(self):
        with self.assertRaises(ValueError):
            self.app("administrator,")
        with self.assertRaises(TypeError):
            create_app({DIGEST_ENV: DIGEST, ACCOUNTS_ENV: "administrator", AUDIT_ENV: self.audit_path}, import_application=1)

    def test_browser_csrf_checks_precede_import_dispatch(self):
        from tools.admin_auth import ORIGIN_ENV

        origin = "https://admin.example.test"
        app = create_app({DIGEST_ENV: DIGEST, ACCOUNTS_ENV: "administrator",
                          ORIGIN_ENV: origin, AUDIT_ENV: self.audit_path}, import_application=self.handler)
        for headers in ({"HTTP_ORIGIN": origin},
                        {"HTTP_ORIGIN": "https://evil.test", "HTTP_X_CSRF_PROTECTION": "1"},
                        {"HTTP_COOKIE": "session=synthetic"},
                        {"HTTP_ORIGIN": origin, "HTTP_X_CSRF_PROTECTION": "1",
                         "HTTP_SEC_FETCH_SITE": "cross-site"}):
            self.assertEqual(self.request(app, **AUTH, **headers)["status"], "403 Forbidden")
        self.assertEqual(self.calls, [])
        self.assertEqual(self.request(app, **AUTH, HTTP_ORIGIN=origin,
                                      HTTP_X_CSRF_PROTECTION="1")["status"], "200 OK")
        self.assertEqual(len(self.calls), 1)
