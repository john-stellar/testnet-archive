import io
import unittest
from wsgiref.util import setup_testing_defaults

from tools.admin_sessions import COOKIE, SessionStore, protect_sessions


class AdminSessionTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.allowed = True
        self.store = SessionStore(lifetime=10, idle=4, capacity=2, clock=lambda: self.now)

        def authenticate(app):
            def wrapped(env, start):
                if env.get("HTTP_AUTHORIZATION") != "Bearer synthetic":
                    start("401 Unauthorized", [])
                    return [b""]
                env["REMOTE_USER"] = "administrator"
                return app(env, start)
            return wrapped

        def authorize(app):
            def wrapped(env, start):
                if not self.allowed or env.get("REMOTE_USER") != "administrator":
                    start("403 Forbidden", [])
                    return [b""]
                return app(env, start)
            return wrapped

        def app(env, start):
            self.assertNotIn("HTTP_COOKIE", env)
            self.assertNotIn("HTTP_AUTHORIZATION", env)
            self.assertEqual(env["AUTH_TYPE"], "Session")
            start("200 OK", [("Cache-Control", "public")])
            return [b"ok"]

        self.app = protect_sessions(app, authenticate, authorize, "https://admin.example", self.store)

    def request(self, path="/admin/whoami", method="GET", cookie=None, **overrides):
        env = {}
        setup_testing_defaults(env)
        env.update(PATH_INFO=path, REQUEST_METHOD=method, HTTP_ORIGIN="https://admin.example",
                   REMOTE_USER="administrator", **{"wsgi.url_scheme": "https", "wsgi.input": io.BytesIO()})
        if cookie is not None:
            env["HTTP_COOKIE"] = cookie
        if method not in ("GET", "HEAD"):
            env["HTTP_X_CSRF_PROTECTION"] = "1"
        env.update(overrides)
        result = []
        list(self.app(env, lambda status, headers, exc_info=None: result.extend([status, dict(headers)])))
        self.assertEqual(result[1]["Cache-Control"], "no-store")
        return result

    def login(self, cookie=None):
        status, headers = self.request("/admin/session/login", "POST", cookie,
                                       HTTP_AUTHORIZATION="Bearer synthetic")
        self.assertEqual(status, "204 No Content")
        for flag in ("Secure", "HttpOnly", "SameSite=Strict", "Path=/", "Max-Age=10"):
            self.assertIn(flag, headers["Set-Cookie"])
        return headers["Set-Cookie"].split(";", 1)[0]

    def test_requires_authentication_and_authorization(self):
        self.assertTrue(self.request()[0].startswith("401"))
        self.assertTrue(self.request("/admin/session/login", "POST")[0].startswith("401"))
        cookie = self.login()
        self.assertTrue(self.request(cookie=cookie)[0].startswith("200"))
        self.allowed = False
        self.assertTrue(self.request(cookie=cookie)[0].startswith("403"))
        self.assertTrue(self.request("/admin/session/login", "POST", HTTP_AUTHORIZATION="Bearer synthetic")[0].startswith("403"))

    def test_rotation_logout_and_ambiguous_cookie(self):
        old = self.login()
        new = self.login(old)
        self.assertNotEqual(old, new)
        self.assertTrue(self.request(cookie=old)[0].startswith("401"))
        self.assertTrue(self.request(cookie=f"{new}; {new}")[0].startswith("401"))
        self.assertTrue(self.request(cookie=f"{COOKIE}=invalid")[0].startswith("401"))
        status, headers = self.request("/admin/session/logout", "POST", new)
        self.assertTrue(status.startswith("204"))
        self.assertIn("Max-Age=0", headers["Set-Cookie"])
        self.assertTrue(self.request(cookie=new)[0].startswith("401"))

    def test_idle_and_absolute_deadlines(self):
        cookie = self.login()
        self.now = 4
        self.assertTrue(self.request(cookie=cookie)[0].startswith("401"))
        cookie = self.login()
        for self.now in (7, 10, 13):
            self.assertTrue(self.request(cookie=cookie)[0].startswith("200"))
        self.now = 14
        self.assertTrue(self.request(cookie=cookie)[0].startswith("401"))

    def test_https_and_csrf(self):
        cookie = self.login()
        self.assertTrue(self.request(cookie=cookie, **{"wsgi.url_scheme": "http"})[0].startswith("403"))
        for origin in ("", "null", "https://evil.example"):
            for path in ("/admin/session/login", "/admin/session/logout", "/admin/change"):
                self.assertTrue(self.request(path, "POST", cookie, HTTP_ORIGIN=origin)[0].startswith("403"))
        self.assertTrue(self.request("/admin/session/logout", "GET", cookie)[0].startswith("400"))
        self.assertTrue(self.request("/admin/change", "POST", cookie)[0].startswith("200"))

    def test_capacity_and_digest_only(self):
        first, second = self.login(), self.login()
        self.assertTrue(self.request("/admin/session/login", "POST", HTTP_AUTHORIZATION="Bearer synthetic")[0].startswith("503"))
        self.assertEqual(len(self.store._sessions), 2)
        self.assertTrue(all(isinstance(key, bytes) and len(key) == 32 for key in self.store._sessions))
        self.assertTrue(self.request(cookie=first)[0].startswith("200"))
        self.assertTrue(self.request(cookie=second)[0].startswith("200"))
        self.now = 4
        self.login()
        self.assertEqual(len(self.store._sessions), 1)

    def test_csrf_rejection_precedes_session_issue_revoke_and_dispatch(self):
        login = "/admin/session/login"
        logout = "/admin/session/logout"
        for path in (login, logout, "/admin/change"):
            self.assertEqual(self.request(path, "POST", HTTP_X_CSRF_PROTECTION="",
                                          HTTP_AUTHORIZATION="Bearer synthetic")[0], "403 Forbidden")
        self.assertFalse(self.store._sessions)
        cookie = self.login()
        for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
            self.assertEqual(self.request("/admin/change", method, cookie,
                                          HTTP_X_CSRF_PROTECTION="")[0], "403 Forbidden")
        self.assertEqual(self.request(logout, "POST", cookie,
                                      HTTP_X_CSRF_PROTECTION="")[0], "403 Forbidden")
        self.assertEqual(self.request(logout, "POST", cookie,
                                      HTTP_SEC_FETCH_SITE="cross-site")[0], "403 Forbidden")
        self.assertEqual(self.request(cookie=cookie)[0], "200 OK")
        self.assertEqual(self.request(logout, "POST", cookie)[0], "204 No Content")
        self.assertEqual(self.request(cookie=cookie)[0], "401 Unauthorized")

    def test_real_authentication_authorization_and_session_composition(self):
        import hashlib
        from functools import partial
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from tools.admin_audit import AuditLog
        from tools.admin_auth import protect_admin, _admin_routes
        from tools.authorization import require_administrator

        origin = "https://admin.example"
        token = "ab" * 32
        digest = hashlib.sha256(token.encode("ascii")).hexdigest()
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        audit = AuditLog(Path(folder.name) / "audit.sqlite3")
        self.app = protect_sessions(
            _admin_routes,
            partial(protect_admin, token_sha256=digest, trusted_origin=origin, audit=audit),
            partial(require_administrator, configured_accounts="administrator"),
            origin, self.store,
        )
        status, headers = self.request("/admin/session/login", "POST",
                                       HTTP_AUTHORIZATION="Bearer " + token)
        self.assertEqual(status, "204 No Content")
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        self.assertEqual(self.request(cookie=cookie)[0], "200 OK")
        self.assertEqual(self.request("/admin/session/logout", "POST", cookie,
                                      HTTP_X_CSRF_PROTECTION="")[0], "403 Forbidden")
        self.assertEqual(self.request(cookie=cookie)[0], "200 OK")
