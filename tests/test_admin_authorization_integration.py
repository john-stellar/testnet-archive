import hashlib
import unittest
import tempfile
from pathlib import Path

from tools import admin_auth
from wsgiref.util import setup_testing_defaults
from wsgiref.validate import validator


class AdministratorApplicationTests(unittest.TestCase):
    def request(self, accounts, token="ab" * 32, **overrides):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        settings = {admin_auth.DIGEST_ENV: hashlib.sha256(b"ab" * 32).hexdigest(),
                    admin_auth.AUDIT_ENV: Path(folder.name) / "audit.sqlite3"}
        if accounts is not None:
            settings[admin_auth.ACCOUNTS_ENV] = accounts
        app = validator(admin_auth.create_app(settings))
        environ = {}
        setup_testing_defaults(environ)
        environ.update({"QUERY_STRING": "", "PATH_INFO": "/admin/whoami",
                        "wsgi.url_scheme": "https", "HTTP_AUTHORIZATION": "Bearer " + token})
        environ.update(overrides)
        response = []

        def start_response(status, headers, exc_info=None):
            response.append((status, dict(headers)))
            return lambda data: None

        result = app(environ, start_response)
        try:
            body = b"".join(result)
        finally:
            result.close()
        return (*response[0], body)

    def test_authenticated_principal_requires_explicit_grant(self):
        for accounts in (None, "", "other-account", "Administrator", "*"):
            with self.subTest(accounts=accounts):
                for path, method in (("/admin/whoami", "GET"), ("/admin/jobs", "POST")):
                    status, headers, _ = self.request(accounts, PATH_INFO=path, REQUEST_METHOD=method)
                    self.assertEqual(status, "403 Forbidden")
                    self.assertEqual(headers["Cache-Control"], "no-store")
        status, _, body = self.request("administrator, other-account")
        self.assertEqual(status, "200 OK")
        self.assertIn(b'"principal":"administrator"', body)

    def test_identity_spoofing_and_authentication_are_independent(self):
        self.assertEqual(self.request("other-account", REMOTE_USER="other-account",
                                      HTTP_X_REMOTE_USER="other-account")[0], "403 Forbidden")
        self.assertEqual(self.request("administrator", token="cd" * 32,
                                      REMOTE_USER="administrator")[0], "401 Unauthorized")

    def test_invalid_allowlist_prevents_startup(self):
        with self.assertRaises(ValueError):
            admin_auth.create_app({admin_auth.DIGEST_ENV: "a" * 64,
                                   admin_auth.ACCOUNTS_ENV: "administrator,"})
