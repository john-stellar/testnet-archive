"""Fail-closed CSRF guard for the dedicated administrator WSGI application."""

from urllib.parse import urlsplit

ORIGIN_ENV = "TESTNET_ARCHIVE_ADMIN_ORIGIN"
SAFE_METHODS = frozenset(("GET", "HEAD"))
CSRF_HEADER = "HTTP_X_CSRF_PROTECTION"


def validate_origin(origin):
    """Require one explicit canonical HTTPS origin, not a host or URL pattern."""
    if origin is None:
        return None
    if (not isinstance(origin, str) or not origin.isascii()
            or any(ord(char) <= 32 or ord(char) == 127 for char in origin)):
        raise ValueError("Administrator origin must be a canonical HTTPS origin")
    try:
        parsed = urlsplit(origin)
        host = parsed.hostname
        port = parsed.port
        if (parsed.scheme != "https" or not host or parsed.username is not None
                or parsed.password is not None or parsed.path or parsed.query
                or parsed.fragment or port == 0 or port == 443):
            raise ValueError
        authority = f"[{host}]" if ":" in host else host
        if port is not None:
            authority += f":{port}"
        if origin != "https://" + authority or any(char in host for char in "%\\*"):
            raise ValueError
    except ValueError:
        raise ValueError("Administrator origin must be a canonical HTTPS origin") from None
    return origin


def _forbidden(start_response):
    body = b"Forbidden: CSRF protection\n"
    start_response("403 Forbidden", [
        ("Content-Type", "text/plain; charset=utf-8"),
        ("Content-Length", str(len(body))),
        ("Cache-Control", "no-store"),
        ("X-Content-Type-Options", "nosniff"),
    ])
    return [body]


def protect_csrf(application, trusted_origin=None, *, allow_verified_bearer=False):
    """Guard unsafe methods before invoking a handler or reading its request body.

    With no configured origin, all browser/session mutations are denied.
    Optional bearer exemption is safe only *inside* trusted authentication:
    that layer must verify an explicit per-request Authorization credential
    and replace AUTH_TYPE and REMOTE_USER, never trust client assertions.
    """
    origin = validate_origin(trusted_origin)

    def guarded(environ, start_response):
        method = environ.get("REQUEST_METHOD")
        if method in SAFE_METHODS:
            # These routes must remain read-only, including any query parameters.
            return application(environ, start_response)

        if environ.get("wsgi.url_scheme") != "https":
            return _forbidden(start_response)

        # A verified, explicit bearer credential is not an ambient browser
        # credential. Do not exempt cookie-bearing or browser-origin requests.
        if (allow_verified_bearer and environ.get("AUTH_TYPE") == "Bearer"
                and environ.get("REMOTE_USER")
                and not any(key in environ for key in
                            ("HTTP_ORIGIN", "HTTP_COOKIE", "HTTP_SEC_FETCH_SITE",
                             "HTTP_REFERER"))):
            return application(environ, start_response)

        # Exact Origin (including scheme and port) rejects sibling subdomains,
        # opaque origins, multiple origins, and requests with missing Origin.
        # The fixed custom header is not a secret: forms cannot set it and
        # cross-origin scripts require preflight, which must not be enabled.
        if (origin is None or environ.get("HTTP_ORIGIN") != origin
                or environ.get(CSRF_HEADER) != "1"
                or environ.get("HTTP_SEC_FETCH_SITE", "same-origin") != "same-origin"):
            return _forbidden(start_response)
        return application(environ, start_response)

    return guarded
