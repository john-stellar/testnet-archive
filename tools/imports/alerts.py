#!/usr/bin/env python3
"""Independently monitor the persistent import queue and notify operators."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
from contextlib import closing
import fcntl
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import time

ACTIVE = ("running", "pausing", "canceling")
EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+")


def read_jobs(database):
    """Read only public progress and lease expiry, never payloads or tokens."""
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro",
                                 uri=True, timeout=5)) as db:
        db.row_factory = sqlite3.Row
        columns = {row["name"] for row in db.execute("PRAGMA table_info(import_jobs)")}
        expiry = "lease_expires_at" if "lease_expires_at" in columns else "NULL"
        return [dict(row) for row in db.execute(
            f"""SELECT id, state, next_object, total_objects, {expiry} AS expires
                FROM import_jobs
                WHERE state IN ('queued','running','pausing','canceling','failed')
                ORDER BY id""")]


def assess(rows, previous, now, stall_seconds):
    """Track unchanged cursors independently of renewing worker leases."""
    observed, alerts = {}, {}
    for row in rows:
        key = str(row["id"])
        state, cursor = row["state"], row["next_object"]
        details = {"job_id": row["id"], "state": state,
                   "next_object": cursor, "total_objects": row["total_objects"]}
        if state == "failed":
            alerts[key + ":failed"] = {"kind": "import-failed", **details}
            continue
        phase = "active" if state in ACTIVE else "queued"
        old = previous.get(key, {})
        since = now
        if (old.get("phase") == phase and old.get("cursor") == cursor
                and old.get("since", now) <= now):
            since = old["since"]
        observed[key] = {"phase": phase, "cursor": cursor, "since": since}
        expired = phase == "active" and (row["expires"] is None or row["expires"] <= now)
        if expired:
            alerts[key + ":expired"] = {"kind": "import-lease-expired", **details}
        elif now - since >= stall_seconds:
            alerts[key + ":stalled"] = {"kind": "import-stalled", **details,
                                       "unchanged_seconds": int(now - since)}
    return observed, alerts


def save_state(path, state):
    """Publish a private snapshot atomically, preserving the last good scan."""
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        temporary = Path(out.name)
        try:
            json.dump(state, out, sort_keys=True)
            out.flush()
            os.fsync(out.fileno())
            out.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def mail_alerts(recipient, alerts):
    body = "\n".join(json.dumps(alert, sort_keys=True) for alert in alerts)
    message = ("To: " + recipient + "\nSubject: Testnet archive import alerts\n"
               "Content-Type: text/plain; charset=UTF-8\n\n" + body + "\n")
    subprocess.run(["/usr/sbin/sendmail", "-oi", "-t"], input=message, text=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   timeout=30, check=True)


def monitor(database, state_path, stall_seconds, recipient=None, *, clock=time.time,
            notify=mail_alerts, queue_depth_threshold=100):
    if (type(queue_depth_threshold) is not int
            or not 1 <= queue_depth_threshold <= 1_000_000):
        raise ValueError("Queue depth threshold must be between 1 and 1000000")
    if database.resolve() == state_path.resolve():
        raise ValueError("Monitor state must not be the job database")
    lock_path = state_path.with_name(state_path.name + ".lock")
    if lock_path.resolve() == database.resolve():
        raise ValueError("Monitor lock must not be the job database")
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        previous = json.loads(state_path.read_text()) if state_path.exists() else {}
        rows = read_jobs(database)
        queue_depth = sum(row["state"] == "queued" for row in rows)
        observed, alerts = assess(rows, previous.get("observed", {}),
                                  clock(), stall_seconds)
        if queue_depth > queue_depth_threshold:
            alerts["queue-depth"] = {
                "kind": "import-queue-depth",
                "queue_depth": queue_depth,
                "threshold": queue_depth_threshold,
            }
        # Notification credit is recipient-specific and retained only while
        # the same condition remains visible. Failed sends are retried.
        sent = set(previous.get("sent", [])) if previous.get("recipient") == recipient else set()
        sent.intersection_update(alerts)
        pending = [alert for key, alert in alerts.items() if key not in sent]
        report = {"queue_depth": queue_depth,
                  "queue_depth_threshold": queue_depth_threshold,
                  "alerts": list(alerts.values()), "failed": len(alerts)}
        print(json.dumps(report), flush=True)
        for alert in alerts.values():
            print("ALERT: " + json.dumps(alert, sort_keys=True), file=sys.stderr)
        try:
            if recipient and pending:
                notify(recipient, pending)
                sent.update(alerts)
        finally:
            save_state(state_path, {"observed": observed, "sent": sorted(sent),
                                    "recipient": recipient})
        return 1 if alerts else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--stall-seconds", type=int, default=3600)
    parser.add_argument("--queue-depth-threshold", type=int, default=100,
                        help="Alert when the number of queued jobs exceeds this count")
    parser.add_argument("--recipient", help="Administrator mailbox via local sendmail")
    args = parser.parse_args(argv)
    if not 1 <= args.stall_seconds <= 604800:
        parser.error("Stall threshold must be between 1 and 604800 seconds")
    if not 1 <= args.queue_depth_threshold <= 1_000_000:
        parser.error("Queue depth threshold must be between 1 and 1000000")
    if args.recipient and not EMAIL.fullmatch(args.recipient):
        parser.error("Recipient must be a single mailbox address")
    try:
        return monitor(args.database, args.state, args.stall_seconds, args.recipient,
                       queue_depth_threshold=args.queue_depth_threshold)
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, subprocess.SubprocessError) as exc:
        # Do not expose paths, email addresses, database contents, or MTA output.
        print("ALERT: import monitoring failed: " + type(exc).__name__, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
