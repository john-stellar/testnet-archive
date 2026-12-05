"""Atomic, bounded bulk-collection progress snapshots and read-only display."""
from datetime import datetime, timezone
from html import escape
import json
import os
from pathlib import Path
import stat
import sqlite3
import tempfile
from uuid import uuid4

SCHEMA = "stellar-testnet-bulk-progress-v1"
PROGRESS_ENV = "TESTNET_ARCHIVE_IMPORT_PROGRESS"
MAX_BYTES = 16384
PHASES = {"discovering", "listing", "processing", "finished", "interrupted"}


class Progress:
    """One writer per private snapshot path; no credentials or raw errors."""
    def __init__(self, path):
        self.path = Path(path)
        if not self.path.is_absolute():
            raise ValueError("Progress path must be absolute")
        self.run_id = uuid4().hex
        self.latest = None

    def publish(self, phase, *, listed=0, downloaded=0, reused=0, failed=0,
                unlisted_resets=None, reset=None):
        record = {
            "schema": SCHEMA, "run_id": self.run_id, "phase": phase,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "listed": listed, "downloaded": downloaded, "reused": reused,
            "failed": failed, "unlisted_resets": unlisted_resets, "reset": reset,
        }
        validate(record)
        stage = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                             dir=self.path.parent, delete=False) as stream:
                stage = Path(stream.name)
                json.dump(record, stream)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(stage, self.path)
            self.latest = record
        finally:
            if stage is not None:
                stage.unlink(missing_ok=True)


    def interrupt(self):
        if self.latest is not None:
            try:
                self.publish("interrupted", **{key: self.latest[key] for key in
                    ("listed", "downloaded", "reused", "failed", "unlisted_resets", "reset")})
            except OSError:
                pass  # Preserve the original failure; the previous snapshot is still valid.


def validate(record):
    if not isinstance(record, dict) or record.get("schema") != SCHEMA:
        raise ValueError("Invalid progress schema")
    if record.get("phase") not in PHASES:
        raise ValueError("Invalid progress phase")
    stamp = datetime.fromisoformat(record["updated_at"])
    if stamp.utcoffset() is None or stamp.utcoffset().total_seconds() != 0:
        raise ValueError("Invalid progress timestamp")
    counts = [record[key] for key in ("listed", "downloaded", "reused", "failed")]
    if any(type(n) is not int or not 0 <= n <= 2**53 - 1 for n in counts):
        raise ValueError("Invalid counts")
    if sum(counts[1:]) > counts[0]:
        raise ValueError("Inconsistent counts")
    pending = record["unlisted_resets"]
    if pending is not None and (type(pending) is not int or not 0 <= pending <= 2**53 - 1):
        raise ValueError("Invalid remaining resets")
    if record["phase"] == "finished" and (pending != 0 or sum(counts[1:]) != counts[0]):
        raise ValueError("Incomplete finished snapshot")
    reset = record["reset"]
    if reset is not None and (not isinstance(reset, str) or
            datetime.strptime(reset, "%Y-%m-%d").date().isoformat() != reset):
        raise ValueError("Invalid reset")
    return record


def read_progress(path):
    # Open only a regular non-symlink file; no FIFO blocking and no writes.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Invalid progress file")
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Progress snapshot exceeds size limit")
    return validate(json.loads(raw))


def progress_section(path):
    heading = '<section aria-labelledby="processing-heading"><h2 id="processing-heading">Processing progress</h2>'
    footer = '<p>Reload this dashboard to read the latest snapshot. Collection does not prove database import or complete network history.</p></section>'
    if not path:
        return heading + "<p>Processing progress is not configured.</p>" + footer
    try:
        row = read_progress(path)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return heading + "<p>Processing progress unavailable; remaining work is unknown.</p>" + footer
    done = row["downloaded"] + row["reused"]
    unattempted = row["listed"] - done - row["failed"]
    pending = row["unlisted_resets"]
    phase = row["phase"]
    label = {"discovering": "Discovering reset scope", "listing": "Listing source batches",
             "processing": "Processing listed batches", "finished": "Pass finished",
             "interrupted": "Pass interrupted"}[phase]
    if row["reset"]:
        label += " (reset " + row["reset"] + ")"
    bar = ""
    if row["listed"] and pending == 0:
        bar = (f'<p><label for="processing-meter">Successfully collected or verified reusable batches</label> '
               f'<progress id="processing-meter" value="{done}" max="{row["listed"]}">'
               f'{done} of {row["listed"]}</progress></p>')
    else:
        bar = "<p>Full-scope progress percentage is unavailable until all resets are listed and batches exist.</p>"
    unknown = ("Reset scope not yet known." if pending is None else
               f"{pending:,} reset(s) still to list." if pending else "All scoped resets listed.")
    return (heading + f"<p>Last recorded state: {escape(label)}. Updated: {escape(row['updated_at'])}.</p>"
            "<p>This is the last recorded snapshot, not a worker heartbeat; an interrupted worker may leave an old snapshot.</p>"
            + bar + f"<p>Listed: {row['listed']:,}; newly collected: {row['downloaded']:,}; "
            f"verified reusable: {row['reused']:,}; failed: {row['failed']:,}.</p>"
            f"<p>Remaining listed batches: {unattempted + row['failed']:,} "
            f"({unattempted:,} not yet attempted; {row['failed']:,} require retry or inspection). "
            f"{unknown}</p>" + footer)

def queued_progress_section(database):
    """Display persisted whole-object checkpoints, prioritizing unfinished jobs."""
    heading = '<section aria-labelledby="queued-processing-heading"><h2 id="queued-processing-heading">Queued import progress</h2>'
    footer = ("<p>Reload to refresh recorded checkpoints. Running state is not a worker heartbeat. "
              "Remaining objects have not been checkpointed; canceled or failed jobs are terminal.</p></section>")
    if not database:
        return heading + "<p>Queued imports are not configured.</p>" + footer
    try:
        if __package__:
            from .import_jobs import JobStore
        else:
            from import_jobs import JobStore
        store = JobStore(database)
        if not store.database.exists():
            return heading + "<p>No queued import jobs.</p>" + footer
        with store.connection() as db:
            rows = db.execute(
                """SELECT id, state, total_objects, next_object FROM import_jobs
                   ORDER BY CASE WHEN state IN ('running','pausing','canceling') THEN 0
                                 WHEN state IN ('queued','paused') THEN 1 ELSE 2 END,
                            id DESC LIMIT 100"""
            ).fetchall()
    except (OSError, ValueError, TypeError, sqlite3.Error):
        return heading + "<p>Queued import progress unavailable; remaining work is unknown.</p>" + footer
    if not rows:
        return heading + "<p>No queued import jobs.</p>" + footer
    items = []
    for row in rows:
        job, state, total, done = row
        if (type(job) is not int or job <= 0 or type(total) is not int or type(done) is not int
                or not 0 <= done <= total or total <= 0):
            return heading + "<p>Queued import progress unavailable; invalid checkpoint.</p>" + footer
        items.append(
            f'<tr><th scope="row"><a href="/admin/imports/jobs/{job}">Job {job}</a></th>'
            f'<td>{escape(state)}</td><td><progress aria-label="Job {job} checkpointed objects" '
            f'value="{done}" max="{total}">{done} of {total}</progress> {done:,} of {total:,}</td>'
            f'<td>{total - done:,}</td></tr>')
    return (heading + '<table><caption>Up to 100 jobs, active work first</caption>'
            '<thead><tr><th scope="col">Job</th><th scope="col">Recorded state</th>'
            '<th scope="col">Checkpointed objects</th><th scope="col">Remaining objects</th></tr></thead>'
            '<tbody>' + ''.join(items) + '</tbody></table>' + footer)
