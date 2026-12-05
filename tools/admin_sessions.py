"""Bounded, server-side administrator sessions for a dedicated HTTPS WSGI app."""

import hashlib
import re
import secrets
import threading
import time
from urllib.parse import urlsplit

COOKIE = "__Host-archive-session"
TOKEN = re.compile(r"[0-9a-f]{64}")


def _digest(token):
    return hashlib.sha256(token.encode("ascii")).digest()


def _cookie_token(environ):
    values = []
    for item in environ.get("HTTP_COOKIE", "").split(";"):
        name, sep, value = item.strip().partition("=")
        if name == COOKIE:
            values.append(value if sep else "")
    return values[0] if len(values) == 1 and TOKEN.fullmatch(values[0]) else None


class SessionStore:
    """One process only; restart revokes all sessions. Never store raw tokens."""

    def __init__(self, lifetime=28800, idle=1800, capacity=1024, clock=time.monotonic):
        if any(type(v) is not int or v <= 0 for v in (lifetime, idle, capacity)) or idle > lifetime:
            raise ValueError("Invalid session limits")
        self.lifetime, self.idle, self.capacity = lifetime, idle, capacity
        self._clock, self._lock, self._sessions = clock, threading.Lock(), {}

    def _prune(self, now):
        for key, (_, expires, last) in list(self._sessions.items()):
            if now >= expires or now >= last + self.idle:
                del self._sessions[key]

    def issue(self, principal, previous=None):
        with self._lock:
            now = self._clock()
            self._prune(now)
            if previous:
                self._sessions.pop(_digest(previous), None)
            if len(self._sessions) >= self.capacity:
                return None
            while True:
                token = secrets.token_hex(32)
                key = _digest(token)
                if key not in self._sessions:
                    break
            self._sessions[key] = (principal, now + self.lifetime, now)
            return token

    def resolve(self, token):
        with self._lock:
            now = self._clock()
            self._prune(now)
            key = _digest(token)
            record = self._sessions.get(key)
            if record is None:
                return None
            principal, expires, _ = record
            self._sessions[key] = (principal, expires, now)
            return principal

    def revoke(self, token):
        with self._lock:
            self._sessions.pop(_digest(token), None)


def _cookie(token, max_age):
    return f"{COOKIE}={token}; Path=/; Max-Age={max_age}; Secure; HttpOnly; SameSite=Strict"


def _reply(start_response, status, cookie=None):
    headers = [] if status.startswith("204") else [("Content-Length", "0")]
    if cookie is not None:
        headers.append(("Set-Cookie", cookie))
    start_response(status, headers)
    return [b""]


def protect_sessions(application, authenticate, authorize, origin, store=None):
    """Wrap a dedicated admin app; authenticate/authorize are trusted WSGI wrappers.

    POST /admin/session/login exchanges fresh authentication for a session.
    POST /admin/session/logout revokes it. All other routes require a session
    and current authorization. Never mount the underlying app separately.
    """
    parsed = urlsplit(origin)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.path or parsed.query or parsed.fragment or any(c.isspace() for c in origin)
            or origin != f"https://{parsed.netloc}"):
        raise ValueError("Expected an exact HTTPS origin")
    # Validate port syntax too.
    _ = parsed.port
    store = SessionStore() if store is None else store

    def issue(environ, start_response):
        principal = environ.get("REMOTE_USER")
        if not isinstance(principal, str) or not principal:
            return _reply(start_response, "403 Forbidden")
        token = store.issue(principal, _cookie_token(environ))
        if token is None:
            return _reply(start_response, "503 Service Unavailable")
        return _reply(start_response, "204 No Content", _cookie(token, store.lifetime))

    login = authenticate(authorize(issue))
    protected = authorize(application)

    def sessions(environ, start_response):
        def no_store(status, headers, exc_info=None):
            headers = [(k, v) for k, v in headers if k.lower() != "cache-control"]
            return start_response(status, headers + [("Cache-Control", "no-store")], exc_info)

        if environ.get("wsgi.url_scheme") != "https":
            return _reply(no_store, "403 Forbidden")
        method = environ.get("REQUEST_METHOD")
        path = environ.get("PATH_INFO")
        if method not in ("GET", "HEAD", "OPTIONS") and environ.get("HTTP_ORIGIN") != origin:
            return _reply(no_store, "403 Forbidden")
        trusted = dict(environ)
        trusted.pop("REMOTE_USER", None)
        trusted.pop("AUTH_TYPE", None)
        if path in ("/admin/session/login", "/admin/session/logout"):
            if method != "POST" or environ.get("QUERY_STRING"):
                return _reply(no_store, "400 Bad Request")
            if path.endswith("/login"):
                return login(trusted, no_store)
            token = _cookie_token(environ)
            if token:
                store.revoke(token)
            return _reply(no_store, "204 No Content", _cookie("", 0))
        token = _cookie_token(environ)
        principal = store.resolve(token) if token else None
        if principal is None:
            return _reply(no_store, "401 Unauthorized")
        trusted.pop("HTTP_COOKIE", None)
        trusted.pop("HTTP_AUTHORIZATION", None)
        trusted["REMOTE_USER"] = principal
        trusted["AUTH_TYPE"] = "Session"
        return protected(trusted, no_store)

    return sessions
