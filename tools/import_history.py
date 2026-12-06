"""Persistent, private history of real bulk import attempts."""

from contextlib import closing
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path
import os
import re
import sqlite3
import stat
import uuid
from urllib.parse import parse_qs

HISTORY_ENV = "TESTNET_ARCHIVE_IMPORT_HISTORY_DB"
HISTORY_ROUTE = "/admin/imports/history"
QUEUE_HISTORY_ROUTE = HISTORY_ROUTE + "/queued"
STATUSES = {"running", "completed", "failed", "interrupted"}


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def connect(path, *, write=False):
    path = Path(path)
    if not path.is_absolute():
        raise ValueError("History database path must be absolute")
    if write:
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or (os.name == "posix" and info.st_mode & 0o077):
        raise ValueError("History database must be a private regular file")
    db = sqlite3.connect(path.as_uri() + ("?mode=rw" if write else "?mode=ro"),
                         uri=True, timeout=10)
    db.row_factory = sqlite3.Row
    return db


class ImportHistory:
    """One durable row per invocation; never overwrite a previous job."""

    def __init__(self, path):
        self.path = Path(path)
        with closing(connect(self.path, write=True)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS import_history (
                    id INTEGER PRIMARY KEY,
                    job_id TEXT NOT NULL UNIQUE,
                    scope TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    status TEXT NOT NULL CHECK(status IN ('running','completed','failed','interrupted')),
                    downloaded INTEGER,
                    reused INTEGER,
                    failed INTEGER
                )
            """)
            db.execute("CREATE INDEX IF NOT EXISTS import_history_status ON import_history(status, id)")
            db.execute("CREATE INDEX IF NOT EXISTS import_history_scope ON import_history(scope, id)")

    def start(self, reset):
        job_id = uuid.uuid4().hex
        with closing(connect(self.path, write=True)) as db, db:
            db.execute(
                "INSERT INTO import_history(job_id, scope, started_at, status) VALUES (?, ?, ?, 'running')",
                (job_id, reset or "all", timestamp()),
            )
        return job_id

    def finish(self, job_id, status, report=None):
        if status not in STATUSES - {"running"}:
            raise ValueError("Invalid terminal job status")
        counts = tuple(report[key] for key in ("downloaded", "reused", "failed")) if report is not None else (None,) * 3
        with closing(connect(self.path, write=True)) as db, db:
            changed = db.execute(
                """UPDATE import_history SET status=?, finished_at=?, downloaded=?, reused=?, failed=?
                   WHERE job_id=? AND status='running'""",
                (status, timestamp(), *counts, job_id),
            )
            if changed.rowcount != 1:
                raise ValueError("Unknown or already finished import job")


def record_bulk_job(collector):
    """Record all real bulk invocations, including failed and interrupted ones."""
    @wraps(collector)
    def recorded(root, reset=None, **kwargs):
        # Validate the only user-provided value persisted in the history.
        if reset is not None and (not isinstance(reset, str) or
                                  not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", reset)):
            raise ValueError("Invalid reset date")
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        path = os.environ.get(HISTORY_ENV) or root.resolve(strict=True) / ".import-history.sqlite3"
        history = ImportHistory(path)
        job_id = history.start(reset)
        try:
            report = collector(root, reset, **kwargs)
        except BaseException as exc:
            history.finish(job_id, "interrupted" if isinstance(exc, (KeyboardInterrupt, SystemExit)) else "failed")
            raise
        history.finish(job_id, "failed" if report["failed"] else "completed", report)
        return report
    return recorded


def history_parameters(query, statuses):
    """Validate the shared bounded literal search and keyset pagination parameters."""
    values = parse_qs(query, keep_blank_values=True, strict_parsing=True,
                      max_num_fields=4, errors="strict") if query else {}
    if any(key not in {"q", "status", "limit", "before"} or len(value) != 1
           for key, value in values.items()):
        raise ValueError("Unknown or repeated history parameter")
    values = {key: value[0] for key, value in values.items()}
    term = values.get("q", "")
    if len(term) > 64 or any(ord(char) < 32 for char in term):
        raise ValueError("Invalid history search")
    status = values.get("status")
    if status is not None and status not in statuses:
        raise ValueError("Invalid history status")

    def number(key, default, maximum):
        value = values.get(key, str(default))
        if not re.fullmatch(r"[0-9]{1,19}", value) or not 1 <= int(value) <= maximum:
            raise ValueError("Invalid history pagination")
        return int(value)

    limit = number("limit", 100, 500)
    before = number("before", 2**63 - 1, 2**63 - 1)
    return term, status, limit, before


def search_history(path, query=""):
    """Search job identifiers, requested reset scopes, and UTC dates; page newest first."""
    term, status, limit, before = history_parameters(query, STATUSES)
    clauses, args = ["id < ?"], [before]
    if status is not None:
        clauses.append("status = ?")
        args.append(status)
    if term:
        clauses.append("(instr(job_id, ?) > 0 OR instr(scope, ?) > 0 OR instr(started_at, ?) > 0)")
        args.extend((term.lower(), term.lower(), term))
    if not path:
        raise OSError("History database not configured")
    with closing(connect(path)) as db:
        rows = db.execute(
            "SELECT * FROM import_history WHERE " + " AND ".join(clauses)
            + " ORDER BY id DESC LIMIT ?", (*args, limit + 1),
        ).fetchall()
    return {"jobs": [dict(row) for row in rows[:limit]],
            "next_before": rows[limit - 1]["id"] if len(rows) > limit else None}
