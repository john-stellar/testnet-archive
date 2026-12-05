"""Private, persistent, append-only administrator request observations."""

import datetime as dt
import os
import sqlite3
import stat
import uuid
from contextlib import closing
from pathlib import Path

AUDIT_ENV = "TESTNET_ARCHIVE_ADMIN_AUDIT_DB"
_METHODS = frozenset(("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"))
# Only explicitly registered, static route names are retained. Unknown paths
# may contain credentials or other personal data.
_ROUTES = frozenset(("/admin/whoami", "/admin/imports"))


class AuditLog:
    def __init__(self, path):
        if not isinstance(path, (str, Path)) or not Path(path).is_absolute():
            raise ValueError("Administrator audit database requires an absolute private path")
        self.path = Path(path)
        # Create privately; never truncate an existing database. The operator
        # must control the parent directory and its SQLite sidecar files.
        try:
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        info = self.path.lstat()
        if not stat.S_ISREG(info.st_mode) or (os.name == "posix" and info.st_mode & 0o077):
            raise ValueError("Administrator audit database must be a private regular file")
        with closing(self.connect()) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS administrator_audit (
                    id INTEGER PRIMARY KEY,
                    request_id TEXT NOT NULL,
                    observed_at_utc TEXT NOT NULL,
                    principal TEXT,
                    method TEXT NOT NULL,
                    route TEXT NOT NULL,
                    event TEXT NOT NULL CHECK(event IN ('denied', 'authenticated', 'response', 'error')),
                    status INTEGER,
                    reason TEXT
                )
            """)

    def connect(self):
        # A removed database is a failure, not a new empty audit history.
        return sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=10)

    def request(self, environ):
        method = environ.get("REQUEST_METHOD")
        route = environ.get("PATH_INFO")
        if isinstance(route, str) and (route == "/admin/imports" or route.startswith("/admin/imports/")):
            route = "/admin/imports"
        return (uuid.uuid4().hex,
                method if isinstance(method, str) and method in _METHODS else "OTHER",
                route if isinstance(route, str) and route in _ROUTES else "unregistered")

    def record(self, request, event, *, principal=None, status=None, reason=None):
        request_id, method, route = request
        stamp = dt.datetime.now(dt.timezone.utc).isoformat()
        with closing(self.connect()) as db, db:
            db.execute("""
                INSERT INTO administrator_audit
                    (request_id, observed_at_utc, principal, method, route, event, status, reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (request_id, stamp, principal, method, route, event, status, reason))
