"""Server-side authentication for the separate administrator WSGI application."""

from functools import partial
import hashlib
import hmac
import json
import os
import re

if __package__:
    from .admin_imports import imports_dashboard
    from .authorization import require_administrator
else:
    from admin_imports import imports_dashboard
    from authorization import require_administrator


DIGEST_ENV = "TESTNET_ARCHIVE_ADMIN_TOKEN_SHA256"
ACCOUNTS_ENV = "ARCHIVE_ADMIN_ACCOUNTS"
_HEX = re.compile(r"[0-9a-f]{64}")
_BEARER = re.compile(r"(?i:Bearer) ([0-9a-f]{64})")


def _json_response(start_response, status, payload, extra=()):
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    start_response(status, [
        ("Content-Type", "application/json; charset=utf-8"),
        ("Content-Length", str(len(body))),
        ("Cache-Control", "no-store"),
        ("X-Content-Type-Options", "nosniff"),
        *extra,
    ])
    return [body]


def protect_admin(application, token_sha256):
    """Authenticate every request before calling an administrator-only app.

    Configuration is a lowercase SHA-256 digest of a randomly generated
    256-bit hexadecimal bearer credential, not a human password.
    Trust the WSGI server's scheme, never a client-supplied forwarding header.
    """
    if not isinstance(token_sha256, str) or not _HEX.fullmatch(token_sha256):
        raise ValueError("Administrator token digest must be 64 lowercase hex characters")
    expected = bytes.fromhex(token_sha256)

    def authenticated(environ, start_response):
        if environ.get("wsgi.url_scheme") != "https":
            return _json_response(start_response, "403 Forbidden", {"error": "HTTPS required"})
        # Never accept credentials from cookies, query strings, or form bodies.
        if environ.get("QUERY_STRING"):
            return _json_response(start_response, "400 Bad Request", {"error": "Query not supported"})
        header = environ.get("HTTP_AUTHORIZATION", "")
        match = _BEARER.fullmatch(header) if isinstance(header, str) else None
        if match is None or not hmac.compare_digest(
            hashlib.sha256(match[1].encode("ascii")).digest(), expected
        ):
            return _json_response(start_response, "401 Unauthorized",
                                  {"error": "Administrator authentication required"},
                                  [("WWW-Authenticate", 'Bearer realm="archive-admin"')])

        # Do not expose the credential to downstream handlers. Replace any
        # asserted identity rather than trusting input from a proxy or client.
        trusted = dict(environ)
        trusted.pop("HTTP_AUTHORIZATION", None)
        trusted["REMOTE_USER"] = "administrator"
        trusted["AUTH_TYPE"] = "Bearer"

        def no_store(status, headers, exc_info=None):
            headers = [(name, value) for name, value in headers
                       if name.lower() != "cache-control"]
            headers.append(("Cache-Control", "no-store"))
            return start_response(status, headers, exc_info)

        return application(trusted, no_store)

    return authenticated


def _admin_routes(environ, start_response, *, inventory_database=None):
    path = environ.get("PATH_INFO")
    if path not in {"/admin/whoami", "/admin/imports"}:
        return _json_response(start_response, "404 Not Found", {"error": "Not found"})
    if environ.get("REQUEST_METHOD") != "GET":
        return _json_response(start_response, "405 Method Not Allowed",
                              {"error": "Method not allowed"}, [("Allow", "GET")])
    if path == "/admin/imports":
        return imports_dashboard(start_response, inventory_database)
    return _json_response(start_response, "200 OK",
                          {"authenticated": True, "principal": environ["REMOTE_USER"]})


def create_app(environ=None):
    """Create the administrator app with authentication and explicit authorization."""
    settings = os.environ if environ is None else environ
    routes = partial(_admin_routes, inventory_database=settings.get("TESTNET_ARCHIVE_SOURCE_INVENTORY_DATABASE"))
    authorized_routes = require_administrator(routes, settings.get(ACCOUNTS_ENV))
    return protect_admin(authorized_routes, settings.get(DIGEST_ENV))
