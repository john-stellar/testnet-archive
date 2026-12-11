"""Persistent import job controls; workers stop at whole-object boundaries."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import fcntl
import json
import logging
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlencode

if __package__:
    from .job_metrics import JobMetrics
    from .import_history import history_parameters
    from .import_object_resolution import unique_fields
else:
    from job_metrics import JobMetrics
    from import_history import history_parameters
    from import_object_resolution import unique_fields

JOBS_ROUTE = "/admin/imports/jobs"
FAILED_BATCH_ROUTE = "/admin/imports/failed-batches"
JOBS_ENV = "TESTNET_ARCHIVE_IMPORT_JOBS_DATABASE"
JOB_PATH = re.compile(r"/admin/imports/jobs/([1-9][0-9]{0,17})(?:/(pause|resume|cancel))?")

TRANSITIONS = {
    "pause": {"queued": "paused", "running": "pausing"},
    "resume": {"paused": "queued"},
    "cancel": {"queued": "canceled", "paused": "canceled",
               "running": "canceling", "pausing": "canceling"},
}


DEFAULT_LEASE_SECONDS = 300
ACTIVE_STATES = ("running", "pausing", "canceling")


class LeaseLost(RuntimeError):
    """The job no longer has the caller's unexpired claim."""


class JobStore:
    """SQLite transactions serialize claims, checkpoints and control requests."""

    def __init__(self, database, *, lease_seconds=DEFAULT_LEASE_SECONDS, clock=time.time):
        if type(lease_seconds) is not int or not 1 <= lease_seconds <= 86400:
            raise ValueError("Lease duration must be between 1 and 86400 seconds")
        self.database = Path(database).resolve()
        self.lease_seconds = lease_seconds
        self.clock = clock

    @contextmanager
    def connection(self, *, write=False):
        uri = self.database.as_uri() + ("?mode=rwc" if write else "?mode=ro")
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            if write:
                db.execute("BEGIN IMMEDIATE")
                db.execute("""CREATE TABLE IF NOT EXISTS import_jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    scan_id INTEGER NOT NULL,
                    objects TEXT NOT NULL,
                    total_objects INTEGER NOT NULL CHECK(total_objects > 0),
                    next_object INTEGER NOT NULL DEFAULT 0
                        CHECK(next_object >= 0 AND next_object <= total_objects),
                    state TEXT NOT NULL CHECK(state IN ('queued','running','pausing',
                        'paused','canceling','canceled','completed','failed')),
                    lease_token TEXT,
                    lease_expires_at REAL,
                    object_started INTEGER NOT NULL DEFAULT 0
                )""")
                # Existing SQLite queues are upgraded inside the same write
                # transaction; pre-lease active rows are treated as abandoned.
                columns = {row["name"] for row in db.execute("PRAGMA table_info(import_jobs)")}
                if "lease_token" not in columns:
                    db.execute("ALTER TABLE import_jobs ADD COLUMN lease_token TEXT")
                if "lease_expires_at" not in columns:
                    db.execute("ALTER TABLE import_jobs ADD COLUMN lease_expires_at REAL")
                if "object_started" not in columns:
                    db.execute("ALTER TABLE import_jobs ADD COLUMN object_started INTEGER NOT NULL DEFAULT 0")
                for name, declaration in (
                    ("resource_started_at", "REAL"),
                    ("resource_network_bytes", "INTEGER NOT NULL DEFAULT 0"),
                    ("resource_disk_bytes", "INTEGER NOT NULL DEFAULT 0"),
                ):
                    if name not in columns:
                        db.execute(f"ALTER TABLE import_jobs ADD COLUMN {name} {declaration}")
                db.execute("""CREATE TABLE IF NOT EXISTS import_job_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id INTEGER NOT NULL,
                    object_index INTEGER NOT NULL CHECK(object_index >= 0),
                    started_at REAL NOT NULL,
                    finished_at REAL,
                    retry INTEGER NOT NULL CHECK(retry IN (0, 1)),
                    outcome TEXT NOT NULL CHECK(outcome IN
                        ('running', 'succeeded', 'failed', 'interrupted'))
                )""")
                db.execute("CREATE INDEX IF NOT EXISTS import_job_attempts_started_idx "
                           "ON import_job_attempts(started_at)")
                db.execute("CREATE INDEX IF NOT EXISTS import_job_attempts_job_object_idx "
                           "ON import_job_attempts(job_id, object_index, id)")
            yield db

    @staticmethod
    def public(row):
        return {key: row[key] for key in
                ("id", "scan_id", "total_objects", "next_object", "state")}

    def enqueue(self, plan):
        objects = plan["objects"]
        if not objects:
            raise ValueError("No listed objects to import")
        with self.connection(write=True) as db:
            job_id = db.execute(
                "INSERT INTO import_jobs(scan_id, objects, total_objects, state) "
                "VALUES (?, ?, ?, 'queued')",
                (plan["scan_id"], json.dumps(objects, separators=(",", ":")), len(objects)),
            ).lastrowid
            return self.public(db.execute("SELECT * FROM import_jobs WHERE id = ?", (job_id,)).fetchone())

    def list(self):
        if not self.database.exists():
            return []
        with self.connection() as db:
            return [self.public(row) for row in db.execute(
                "SELECT * FROM import_jobs ORDER BY id DESC LIMIT 100")]

    def history(self, query=""):
        """Search all persisted queue jobs, including terminal ones, without duplicating state."""
        statuses = {"queued", "running", "pausing", "paused", "canceling", "canceled", "completed", "failed"}
        term, status, limit, before = history_parameters(query, statuses)
        if not self.database.exists():
            return {"jobs": [], "next_before": None}
        clauses, args = ["id < ?"], [before]
        if status is not None:
            clauses.append("state = ?")
            args.append(status)
        if term:
            clauses.append("""(instr(CAST(id AS TEXT), ?) > 0
                OR instr(CAST(scan_id AS TEXT), ?) > 0
                OR EXISTS (SELECT 1 FROM json_each(import_jobs.objects)
                           WHERE instr(json_extract(value, '$.reset_date'), ?) > 0))""")
            args.extend((term, term, term))
        with self.connection() as db:
            rows = db.execute("SELECT * FROM import_jobs WHERE " + " AND ".join(clauses)
                              + " ORDER BY id DESC LIMIT ?", (*args, limit + 1)).fetchall()
        return {"jobs": [self.public(row) for row in rows[:limit]],
                "next_before": rows[limit - 1]["id"] if len(rows) > limit else None}

    def failed_batches(self, query=""):
        """Read terminal failures at their durable cursor, not every pending object."""
        term, _, limit, before = history_parameters(query, {"failed"})
        if not self.database.exists():
            return {"batches": [], "next_before": None}
        clauses = ["state = 'failed'", "id < ?", "next_object < total_objects"]
        args = [before]
        if term:
            clauses.append("""(instr(CAST(id AS TEXT), ?) > 0
                OR instr(CAST(scan_id AS TEXT), ?) > 0
                OR instr(json_extract(objects, '$[' || next_object || '].reset_date'), ?) > 0
                OR instr(json_extract(objects, '$[' || next_object || '].object_key'), ?) > 0)""")
            args.extend((term, term, term, term))
        with self.connection() as db:
            rows = db.execute(
                "SELECT * FROM import_jobs WHERE " + " AND ".join(clauses)
                + " ORDER BY id DESC LIMIT ?", (*args, limit + 1),
            ).fetchall()
        batches = []
        for row in rows[:limit]:
            objects = json.loads(row["objects"])
            batch = objects[row["next_object"]]
            batches.append({
                "job_id": row["id"],
                "scan_id": row["scan_id"],
                "object_index": row["next_object"],
                "batch": {key: batch[key] for key in
                          ("reset_date", "object_key", "first_ledger", "last_ledger", "size_bytes")
                          if key in batch},
            })
        return {"batches": batches,
                "next_before": rows[limit - 1]["id"] if len(rows) > limit else None}

    def get(self, job_id):
        if not self.database.exists():
            return None
        with self.connection() as db:
            row = db.execute("SELECT * FROM import_jobs WHERE id = ?", (job_id,)).fetchone()
            return self.public(row) if row else None

    def metrics(self, job_id):
        """Read the latest checkpoint measurement without upgrading the queue."""
        if not self.database.exists():
            return None
        with self.connection() as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' "
                              "AND name = 'import_job_metrics'").fetchone():
                return None
            row = db.execute("SELECT snapshot FROM import_job_metrics WHERE job_id = ?",
                             (job_id,)).fetchone()
            return json.loads(row["snapshot"]) if row else None

    def metrics_history(self, period_start=None, period_end=None):
        """Read durable per-claim usage snapshots without upgrading the queue."""
        if not self.database.exists():
            return None
        with self.connection() as db:
            if not db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' "
                    "AND name = 'import_job_metrics_history'").fetchone():
                return None
            clauses, args = [], []
            if period_start is not None:
                clauses.append("recorded_at >= ?")
                args.append(period_start)
            if period_end is not None:
                clauses.append("recorded_at < ?")
                args.append(period_end)
            query = "SELECT snapshot FROM import_job_metrics_history"
            if clauses:
                query += " WHERE " + " AND ".join(clauses)
            query += " ORDER BY recorded_at, claim_id"
            return [json.loads(row["snapshot"]) for row in db.execute(query, args)]

    @staticmethod
    def _store_claim_metrics(db, job_id, snapshot):
        db.execute("""CREATE TABLE IF NOT EXISTS import_job_metrics_history (
            claim_id TEXT PRIMARY KEY,
            job_id INTEGER NOT NULL,
            recorded_at TEXT NOT NULL,
            snapshot TEXT NOT NULL
        )""")
        db.execute("""CREATE INDEX IF NOT EXISTS import_job_metrics_history_recorded_at
            ON import_job_metrics_history(recorded_at)""")
        db.execute("""INSERT INTO import_job_metrics_history(
            claim_id, job_id, recorded_at, snapshot
        ) VALUES (?, ?, ?, ?)
        ON CONFLICT(claim_id) DO UPDATE SET
            job_id = excluded.job_id,
            recorded_at = excluded.recorded_at,
            snapshot = excluded.snapshot""",
                   (snapshot["claim_id"], job_id, snapshot["recorded_at"],
                    json.dumps(snapshot, allow_nan=False)))

    def record_metrics(self, job, metrics):
        """Persist the final snapshot for a claim, including interrupted claims."""
        snapshot = metrics.snapshot(job)
        with self.connection(write=True) as db:
            self._store_claim_metrics(db, job["id"], snapshot)
        return snapshot

    def control(self, job_id, action):
        if not self.database.exists():
            return None
        with self.connection(write=True) as db:
            row = db.execute("SELECT * FROM import_jobs WHERE id = ?", (job_id,)).fetchone()
            if row is None:
                return None
            target = TRANSITIONS[action].get(row["state"])
            if target is None:
                raise ValueError("Control is not valid in this job state")
            db.execute("UPDATE import_jobs SET state = ? WHERE id = ?", (target, job_id))
            return {**self.public(row), "state": target}

    @staticmethod
    def _recover(db, now):
        """Recover expired or pre-lease active jobs without moving their cursor."""
        db.execute("""
            UPDATE import_job_attempts
            SET outcome = 'interrupted', finished_at = ?
            WHERE outcome = 'running'
              AND job_id IN (
                  SELECT id FROM import_jobs
                  WHERE state IN ('running', 'pausing', 'canceling')
                    AND (lease_token IS NULL OR lease_expires_at IS NULL
                         OR lease_expires_at <= ?)
              )
        """, (now, now))
        return db.execute("""
            UPDATE import_jobs
            SET state = CASE state WHEN 'running' THEN 'queued'
                                   WHEN 'pausing' THEN 'paused'
                                   WHEN 'canceling' THEN 'canceled' END,
                lease_token = NULL, lease_expires_at = NULL
            WHERE state IN ('running', 'pausing', 'canceling')
              AND (lease_token IS NULL OR lease_expires_at IS NULL OR lease_expires_at <= ?)
        """, (now,)).rowcount

    def recover_abandoned(self):
        """Resolve abandoned jobs while preserving live leases and terminal states."""
        if not self.database.exists():
            return 0
        with self.connection(write=True) as db:
            return self._recover(db, self.clock())

    def claim(self, *, recover=True):
        if not self.database.exists():
            return None
        with self.connection(write=True) as db:
            now = self.clock()
            if recover:
                self._recover(db, now)
            row = db.execute("SELECT * FROM import_jobs WHERE state = 'queued' ORDER BY id LIMIT 1").fetchone()
            if row is None:
                return None
            token = uuid.uuid4().hex
            db.execute("""UPDATE import_jobs SET state = 'running', lease_token = ?,
                          lease_expires_at = ? WHERE id = ?""",
                       (token, now + self.lease_seconds, row["id"]))
            # Keep lease credentials private; only the worker receives the token.
            return {**self.public(row), "state": "running", "lease_token": token}, json.loads(row["objects"])

    @staticmethod
    def _owned(db, job_id, token, now):
        row = db.execute("SELECT * FROM import_jobs WHERE id = ?", (job_id,)).fetchone()
        if (row is None or row["state"] not in ACTIVE_STATES or not token
                or row["lease_token"] != token or row["lease_expires_at"] is None
                or row["lease_expires_at"] <= now):
            raise LeaseLost("Job lease is no longer owned by this worker")
        return row

    def renew(self, job_id, token):
        """Extend a live claim only; an expired claim cannot be resurrected."""
        with self.connection(write=True) as db:
            now = self.clock()
            self._owned(db, job_id, token, now)
            db.execute("UPDATE import_jobs SET lease_expires_at = ? WHERE id = ?",
                       (now + self.lease_seconds, job_id))

    def resource_time_remaining(self, job_id, token, max_seconds):
        """Persist the first execution time; pausing/recovery cannot reset a budget."""
        with self.connection(write=True) as db:
            now = self.clock()
            row = self._owned(db, job_id, token, now)
            started = row["resource_started_at"]
            if started is None:
                started = now
                db.execute("UPDATE import_jobs SET resource_started_at = ? WHERE id = ?",
                           (started, job_id))
            return max(0, max_seconds - max(0, now - started))

    def reserve_resources(self, job_id, token, network, disk, max_network, max_disk):
        """Debit before I/O, retaining reservations even after a crash or retry."""
        if any(type(n) is not int or n < 0 for n in (network, disk)):
            raise ValueError("Invalid resource reservation")
        with self.connection(write=True) as db:
            row = self._owned(db, job_id, token, self.clock())
            network += row["resource_network_bytes"]
            disk += row["resource_disk_bytes"]
            if network > max_network or disk > max_disk:
                raise ValueError("Job resource budget exceeded")
            db.execute("""UPDATE import_jobs SET resource_network_bytes = ?,
                          resource_disk_bytes = ? WHERE id = ?""",
                       (network, disk, job_id))

    def boundary(self, job_id, *, token, completed=False, failed=False, requeue=False, started=False,
                 metrics=None):
        """Advance only after successful publication or verification of one batch."""
        with self.connection(write=True) as db:
            now = self.clock()
            row = self._owned(db, job_id, token, now)
            cursor = row["next_object"] + int(completed)
            state = row["state"]
            if state == "canceling":
                state = "canceled"
            elif cursor == row["total_objects"]:
                state = "completed"
            elif state == "pausing":
                state = "paused"
            elif failed:
                state = "failed"
            elif requeue:
                state = "queued"
            active = state in ACTIVE_STATES
            retry_object = bool(row["object_started"])
            # Persist the attempt before invoking the collector. Clear it only
            # when the same transaction advances the whole-object cursor.
            object_started = 0 if completed else int(
                row["object_started"] or (started and state == "running"))
            db.execute("""UPDATE import_jobs SET state = ?, next_object = ?,
                          lease_token = ?, lease_expires_at = ?, object_started = ? WHERE id = ?""",
                       (state, cursor, token if active else None,
                        now + self.lease_seconds if active else None, object_started, job_id))
            if completed or failed:
                outcome = "failed" if failed else "succeeded"
                db.execute("""UPDATE import_job_attempts
                    SET outcome = ?, finished_at = ?
                    WHERE id = (
                        SELECT id FROM import_job_attempts
                        WHERE job_id = ? AND object_index = ? AND outcome = 'running'
                        ORDER BY id DESC LIMIT 1
                    )""", (outcome, now, job_id, row["next_object"]))
            result = {**self.public(row), "state": state, "next_object": cursor}
            if metrics is not None:
                snapshot = metrics.snapshot(result)
                db.execute("""CREATE TABLE IF NOT EXISTS import_job_metrics (
                    job_id INTEGER PRIMARY KEY, snapshot TEXT NOT NULL
                )""")
                db.execute("""INSERT INTO import_job_metrics(job_id, snapshot) VALUES (?, ?)
                    ON CONFLICT(job_id) DO UPDATE SET snapshot = excluded.snapshot""",
                           (job_id, json.dumps(snapshot, allow_nan=False)))
                self._store_claim_metrics(db, job_id, snapshot)
            if started and state == "running":
                db.execute("""INSERT INTO import_job_attempts
                    (job_id, object_index, started_at, retry, outcome)
                    VALUES (?, ?, ?, ?, 'running')""",
                           (job_id, row["next_object"], now, int(retry_object)))
                result["retry_object"] = retry_object
            return result


MAX_WORKERS = 32
PROCESSING_LOG = logging.getLogger("testnet_archive.processing")
PROCESSING_LOG.addHandler(logging.NullHandler())


def configure_processing_logs(stream=None):
    """Route worker JSON events to stderr, independently of stdout reports."""
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(message)s"))
    PROCESSING_LOG.addHandler(handler)
    PROCESSING_LOG.setLevel(logging.INFO)
    PROCESSING_LOG.propagate = False


def processing_event(event, job, attempt_id, *, level=logging.INFO, **details):
    """Allowlist job fields; never serialize a claim, raw object, or exception."""
    PROCESSING_LOG.log(level, json.dumps({
        "schema": "testnet-archive.processing.v1",
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "level": logging.getLevelName(level).lower(),
        "event": event,
        "attempt_id": attempt_id,
        "job_id": job["id"],
        "scan_id": job["scan_id"],
        "state": job["state"],
        "next_object": job["next_object"],
        "total_objects": job["total_objects"],
        **details,
    }, separators=(",", ":")))


def object_log_fields(obj, index):
    """Use the scan and ordinal as identity; include only bounded public metadata."""
    fields = {"object_index": index}
    if isinstance(obj, dict):
        reset = obj.get("reset_date")
        if isinstance(reset, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", reset):
            fields["reset_date"] = reset
        for key, maximum in (("first_ledger", 2**32 - 1), ("last_ledger", 2**32 - 1),
                             ("size_bytes", 2**63 - 1)):
            value = obj.get(key)
            if type(value) is int and 0 < value <= maximum:
                fields[key] = value
    return fields


def processing_error(exc):
    """Fixed diagnostic categories, not exception text or arbitrary class names."""
    for kind, label in ((LeaseLost, "lease_lost"), (sqlite3.Error, "database"),
                        (TimeoutError, "timeout"), (OSError, "os_error"),
                        (ValueError, "invalid_value"), (KeyboardInterrupt, "interrupted"),
                        (SystemExit, "interrupted")):
        if isinstance(exc, kind):
            return label
    return "unexpected"


def elapsed_ms(start):
    return max(0, (time.monotonic_ns() - start) // 1_000_000)


@contextmanager
def worker_lock(store):
    lock_path = store.database.with_name(store.database.name + ".worker.lock")
    with lock_path.open("a") as lock:
        # Never unlink the lock file: all workers must lock the same inode.
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def process_claimed(store, process_object, claimed, stop_requested, resume_object=None, job_processor=None):
    """Renew this job's lease during whole-object work, including parallel jobs."""
    job, objects = claimed
    job_id, token = job["id"], job["lease_token"]
    attempt_id = uuid.uuid4().hex  # Independent of the private lease token.
    metrics = JobMetrics(job, claim_id=attempt_id)
    stop = threading.Event()
    lost = threading.Event()

    def heartbeat():
        while not stop.wait(store.lease_seconds / 3):
            try:
                store.renew(job_id, token)
            except (LeaseLost, OSError, sqlite3.Error):
                lost.set()
                return

    def boundary(**kwargs):
        if lost.is_set():
            raise LeaseLost("Job lease renewal failed")
        return store.boundary(job_id, token=token, metrics=metrics, **kwargs)

    started_at = time.monotonic_ns()

    def log(event, **details):
        processing_event(event, job, attempt_id, **details)

    def finish():
        log("job_finished", duration_ms=elapsed_ms(started_at),
            level=logging.WARNING if job["state"] == "failed" else logging.INFO)
        return job

    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    try:
        log("job_claimed")
        for index, obj in enumerate(objects[job["next_object"]:], job["next_object"]):
            job = boundary(requeue=stop_requested(), started=True)
            if job["state"] != "running":
                return finish()
            fields = object_log_fields(obj, index)
            retry = job["retry_object"]
            object_started_at = time.monotonic_ns()
            log("object_started", retry=retry, **fields)
            try:
                processor = (resume_object if retry and resume_object is not None
                             else process_object)
                with metrics:
                    if job_processor is None:
                        processor(obj)
                    else:
                        job_processor(job_id, token, obj, retry)
                metrics.checkpoint(obj)
            except Exception as exc:
                log("object_failed", error_kind=processing_error(exc),
                    duration_ms=elapsed_ms(object_started_at), level=logging.WARNING,
                    retry=retry, **fields)
                job = boundary(failed=True)
                return finish()
            job = boundary(completed=True, requeue=stop_requested())
            log("object_checkpointed", duration_ms=elapsed_ms(object_started_at),
                retry=retry, **fields)
            if job["state"] != "running":
                return finish()
        job = boundary()
        return finish()
    except BaseException as exc:
        # This is the last observed state, not a claim that the queue was updated.
        log("job_interrupted", error_kind=processing_error(exc),
            duration_ms=elapsed_ms(started_at), level=logging.WARNING)
        raise
    finally:
        stop.set()
        thread.join()
        try:
            store.record_metrics(job, metrics)
        except (OSError, sqlite3.Error):
            log("metrics_persistence_failed", error_kind="database", level=logging.WARNING)


def run_next(store, process_object, *, stop_requested=lambda: False, resume_object=None, job_processor=None):
    """Process one FIFO job with a single cooperating worker per database."""
    if stop_requested() or not store.database.exists():
        return None
    with worker_lock(store):
        if stop_requested():
            return None
        claimed = store.claim()
        if claimed is None:
            return None
        return process_claimed(store, process_object, claimed, stop_requested, resume_object, job_processor)


def run_parallel(store, process_object, workers, *, stop_requested=lambda: False, resume_object=None, job_processor=None):
    """Process up to workers distinct FIFO jobs under one coordinator lock."""
    if type(workers) is not int or not 1 <= workers <= MAX_WORKERS:
        raise ValueError("Invalid worker concurrency")
    if stop_requested() or not store.database.exists():
        return []
    with worker_lock(store), ThreadPoolExecutor(max_workers=workers) as pool:
        futures = []
        for index in range(workers):
            if stop_requested():
                break
            claimed = store.claim(recover=(index == 0))
            if claimed is None:
                break
            futures.append(pool.submit(process_claimed, store, process_object,
                                       claimed, stop_requested, resume_object, job_processor))
        # Wait for every claimed job before releasing the coordinator lock,
        # even when a worker raises an infrastructure error.
        return [future.result() for future in futures]


def jobs_request(request, respond, database, resolve):
    """HTTP job controls; the caller must enforce authentication and CSRF."""
    path, method = request.get("PATH_INFO"), request.get("REQUEST_METHOD")
    match = JOB_PATH.fullmatch(path or "")
    if path != JOBS_ROUTE and match is None:
        return respond("404 Not Found", {"error": "Not found"})
    if path == JOBS_ROUTE:
        allowed = ("GET", "POST")
    elif match[2]:
        allowed = ("POST",)
    else:
        allowed = ("GET",)
    if method not in allowed:
        return respond("405 Method Not Allowed", {"error": "Method not allowed"},
                       [("Allow", ", ".join(allowed))])
    try:
        store = JobStore(database)
        if path == JOBS_ROUTE and method == "GET":
            return respond("200 OK", {"jobs": store.list()})
        if path == JOBS_ROUTE:
            try:
                length = int(request.get("CONTENT_LENGTH") or 0)
                if not 0 < length <= 32768 or request.get("CONTENT_TYPE", "").split(";")[0] != "application/json":
                    raise ValueError
                raw = request["wsgi.input"].read(length)
                if len(raw) != length:
                    raise ValueError
                selection = json.loads(raw, object_pairs_hook=unique_fields)
                if (not isinstance(selection, dict) or set(selection) != {"scan_id", "ranges"}
                        or type(selection["scan_id"]) is not int or selection["scan_id"] <= 0):
                    raise ValueError
            except (ValueError, TypeError, RecursionError):
                return respond("400 Bad Request", {"error": "Expected scan_id and ranges as JSON"})
            status, plan = resolve(urlencode({"ranges": json.dumps(selection["ranges"], separators=(",", ":"))}))
            if status != "200 OK":
                return respond(status, plan)
            if plan["scan_id"] != selection["scan_id"]:
                return respond("409 Conflict", {"error": "Inventory changed; confirm the selection again"})
            if not plan["objects"]:
                return respond("400 Bad Request", {"error": "No listed objects to import"})
            return respond("201 Created", store.enqueue(plan))
        job_id = int(match[1])
        try:
            job = store.control(job_id, match[2]) if match[2] else store.get(job_id)
        except ValueError:
            return respond("409 Conflict", {"error": "Control is not valid in this job state"})
        if job is None:
            return respond("404 Not Found", {"error": "Job not found"})
        return respond("200 OK", job)
    except (OSError, sqlite3.Error):
        return respond("503 Service Unavailable", {"error": "Import job store unavailable"})
