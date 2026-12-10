import unittest
from wsgiref.util import setup_testing_defaults
from wsgiref.validate import validator

from tools.authorization import administrator_accounts, require_administrator


class AdministratorAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.calls = []

    def request(self, configuration, **environ):
        def application(request, start_response):
            self.calls.append(request["REMOTE_USER"])
            start_response("200 OK", [("Content-Type", "text/plain")])
            return [b"administrative response"]

        response = []

        def start_response(status, headers, exc_info=None):
            response.append((status, dict(headers)))

        environ.setdefault("SCRIPT_NAME", "")
        environ.setdefault("PATH_INFO", "/admin")
        environ.setdefault("QUERY_STRING", "")
        setup_testing_defaults(environ)
        wrapped = validator(require_administrator(application, configuration))
        result = wrapped(environ, start_response)
        try:
            body = b"".join(result)
        finally:
            result.close()
        return (*response[0], body)

    def test_only_exact_explicit_accounts_are_allowed(self):
        for account in ("account-1", "account-2"):
            status, _, body = self.request("account-1, account-2", REMOTE_USER=account)
            self.assertEqual(status, "200 OK")
            self.assertEqual(body, b"administrative response")
        self.assertEqual(self.calls, ["account-1", "account-2"])

    def test_denied_requests_never_reach_administrative_application(self):
        for method in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
            for account in (None, "", "account-3", "ACCOUNT-1", "account-1 ", "*"):
                with self.subTest(method=method, account=account):
                    fields = {"REQUEST_METHOD": method, "PATH_INFO": "/admin/jobs"}
                    if account is not None:
                        fields["REMOTE_USER"] = account
                    status, headers, body = self.request("account-1", **fields)
                    self.assertEqual(status, "403 Forbidden")
                    self.assertEqual(headers["Cache-Control"], "no-store")
                    self.assertEqual(body, b"Forbidden\n")
        self.assertEqual(self.calls, [])

    def test_client_headers_cannot_grant_access(self):
        status, _, _ = self.request("account-1", HTTP_REMOTE_USER="account-1",
                                    HTTP_X_FORWARDED_USER="account-1",
                                    HTTP_AUTHORIZATION="Bearer account-1",
                                    HTTP_X_ADMIN="true")
        self.assertEqual(status, "403 Forbidden")
        self.assertEqual(self.calls, [])

    def test_missing_or_empty_configuration_denies_everyone(self):
        for configuration in (None, ""):
            status, _, _ = self.request(configuration, REMOTE_USER="account-1")
            self.assertEqual(status, "403 Forbidden")
        self.assertEqual(self.calls, [])

    def test_malformed_configuration_fails_at_startup(self):
        for value in (" ", "account-1,", ",account-1", "account-1,,account-2",
                      "account 1", "account\x00", ["account-1"]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                administrator_accounts(value)

    def test_wildcard_is_not_a_grant_to_other_accounts(self):
        status, _, _ = self.request("*", REMOTE_USER="account-1")
        self.assertEqual(status, "403 Forbidden")
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
