"""Exercise durable, secret-free audit events at the administrator boundary."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from tests.admin.test_admin_auth import admin_auth, DIGEST, TOKEN, request


class AdminAuditTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "audit.sqlite3"
        self.settings = {admin_auth.DIGEST_ENV: DIGEST, admin_auth.ACCOUNTS_ENV: "administrator", admin_auth.AUDIT_ENV: self.path}
        self.app = admin_auth.create_app(self.settings)
        self.auth = {"HTTP_AUTHORIZATION": "Bearer " + TOKEN}

    def rows(self):
        with sqlite3.connect(self.path) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute("SELECT * FROM administrator_audit ORDER BY id")]

    def test_persistent_attributed_events_and_denials(self):
        self.assertEqual(request(self.app, **self.auth)["status"], "200 OK")
        self.assertEqual(request(self.app, REMOTE_USER="spoofed")["status"], "401 Unauthorized")
        self.assertEqual(request(self.app, QUERY_STRING=TOKEN, **self.auth)["status"], "400 Bad Request")
        self.assertEqual(request(self.app, **{"wsgi.url_scheme": "http"})["status"], "403 Forbidden")
        app = admin_auth.create_app(self.settings)
        self.assertEqual(request(app, PATH_INFO="/admin/" + TOKEN, REQUEST_METHOD="POST",
                                 **self.auth)["status"], "404 Not Found")
        rows = self.rows()
        self.assertEqual([(r["event"], r["principal"], r["status"]) for r in rows], [
            ("authenticated", "administrator", None), ("response", "administrator", 200),
            ("denied", None, 401), ("denied", None, 400), ("denied", None, 403),
            ("authenticated", "administrator", None), ("response", "administrator", 404),
        ])
        self.assertEqual(rows[0]["request_id"], rows[1]["request_id"])
        self.assertEqual(rows[5]["request_id"], rows[6]["request_id"])
        self.assertEqual(len({r["request_id"] for r in rows}), 5)
        self.assertEqual(rows[6]["route"], "unregistered")
        self.assertEqual(rows[6]["method"], "POST")
        self.assertTrue(all(r["observed_at_utc"].endswith("+00:00") for r in rows))
        for value in (TOKEN, DIGEST, "spoofed"):
            self.assertNotIn(value, repr(rows))

    def test_import_dispatch_is_logged_without_raw_path(self):
        calls = []
        def handler(environ, start_response):
            calls.append(environ["PATH_INFO"])
            start_response("202 Accepted", [("Content-Type", "text/plain")])
            return [b"queued"]
        app = admin_auth.create_app(self.settings, import_application=handler)
        path = "/admin/imports/jobs/" + TOKEN
        self.assertEqual(request(app, PATH_INFO=path, REQUEST_METHOD="POST", **self.auth)["status"], "202 Accepted")
        self.assertEqual(calls, [path])
        rows = self.rows()
        self.assertEqual([(r["route"], r["event"], r["status"]) for r in rows], [
            ("/admin/imports", "authenticated", None), ("/admin/imports", "response", 202),
        ])
        self.assertNotIn(TOKEN, repr(rows))

    def test_csrf_denial_is_logged_without_dispatch(self):
        handler = Mock()
        app = admin_auth.create_app({**self.settings, admin_auth.ORIGIN_ENV: "https://admin.example.test"},
                                    import_application=handler)
        self.assertEqual(request(app, PATH_INFO="/admin/imports", REQUEST_METHOD="POST",
                                 HTTP_ORIGIN="https://evil.test", **self.auth)["status"], "403 Forbidden")
        handler.assert_not_called()
        self.assertEqual([(r["event"], r["principal"], r["status"]) for r in self.rows()], [
            ("authenticated", "administrator", None), ("response", "administrator", 403),
        ])

    def test_allowlist_denial_records_verified_principal(self):
        app = admin_auth.create_app({**self.settings, admin_auth.ACCOUNTS_ENV: "other"})
        self.assertEqual(request(app, **self.auth)["status"], "403 Forbidden")
        self.assertEqual([(r["event"], r["principal"], r["status"]) for r in self.rows()], [
            ("authenticated", "administrator", None), ("response", "administrator", 403),
        ])

    def test_audit_failure_blocks_dispatch(self):
        handler = Mock()
        app = admin_auth.protect_admin(handler, DIGEST, audit=admin_auth.AuditLog(self.path))
        self.path.unlink()
        with self.assertRaises(sqlite3.Error):
            request(app, **self.auth)
        handler.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_handler_exception_does_not_record_exception_text(self):
        def handler(environ, start_response):
            raise RuntimeError(TOKEN)
        app = admin_auth.protect_admin(handler, DIGEST, audit=admin_auth.AuditLog(self.path))
        with self.assertRaises(RuntimeError):
            request(app, **self.auth)
        rows = self.rows()
        self.assertEqual([r["event"] for r in rows], ["authenticated", "error"])
        self.assertEqual(rows[1]["reason"], "handler_failed")
        self.assertEqual(rows[0]["request_id"], rows[1]["request_id"])
        self.assertNotIn(TOKEN, repr(rows))

    def test_missing_path_refuses_startup(self):
        with self.assertRaises(ValueError):
            admin_auth.create_app({admin_auth.DIGEST_ENV: DIGEST})
        with self.assertRaises(ValueError):
            admin_auth.create_app({admin_auth.DIGEST_ENV: DIGEST, admin_auth.AUDIT_ENV: ":memory:"})


if __name__ == "__main__":
    unittest.main()
