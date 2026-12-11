#!/usr/bin/env python3
"""Independently monitor the persistent import queue and notify operators."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
from contextlib import closing
from datetime import datetime
import fcntl
import json
import math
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
METRICS_SCHEMA = "stellar-testnet-job-metrics-v1"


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


def read_workers(database, now):
    """Read recent worker registrations and derive heartbeat health without writes."""
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro",
                                 uri=True, timeout=5)) as db:
        db.row_factory = sqlite3.Row
        exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'import_workers'").fetchone()
        if not exists:
            return {"configured": False, "status": "unknown", "workers": []}
        rows = db.execute("""SELECT worker_id, heartbeat_seconds, registered_at,
            heartbeat_at, stopped_at FROM import_workers
            ORDER BY registered_at DESC, worker_id LIMIT 100""").fetchall()

    workers = []
    for row in rows:
        age = max(0.0, now - row["heartbeat_at"])
        status = ("stopped" if row["stopped_at"] is not None else
                  "stale" if age >= 3 * row["heartbeat_seconds"] else "online")
        workers.append({
            "worker_id": row["worker_id"],
            "heartbeat_seconds": row["heartbeat_seconds"],
            "registered_at": row["registered_at"],
            "heartbeat_at": row["heartbeat_at"],
            "heartbeat_age_seconds": int(age),
            "stopped_at": row["stopped_at"],
            "status": status,
        })
    current = next((worker for worker in workers if worker["status"] != "stopped"), None)
    status = current["status"] if current else ("stopped" if workers else "unknown")
    return {"configured": True, "status": status, "workers": workers}


def _timestamp_age(value, now):
    if not isinstance(value, str) or len(value) > 64:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return None
        age = now - parsed.timestamp()
    except (ValueError, OverflowError, OSError):
        return None
    return age if math.isfinite(age) and age >= 0 else None


def read_throughput(database, rows, now, freshness_seconds):
    """Aggregate fresh claim-scoped rates for active jobs without exposing raw snapshots."""
    active = [row for row in rows if row["state"] in ACTIVE]
    if not active:
        return {"active_jobs": 0, "measured_jobs": 0, "stale_measurements": 0,
                "unavailable_measurements": 0, "aggregate_objects_per_second": None,
                "jobs": []}

    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro",
                                 uri=True, timeout=5)) as db:
        db.row_factory = sqlite3.Row
        exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'import_job_metrics'").fetchone()
        snapshots = {}
        if exists:
            snapshots = {row["job_id"]: row["snapshot"] for row in db.execute("""
                SELECT metrics.job_id, metrics.snapshot
                FROM import_job_metrics AS metrics
                JOIN import_jobs AS jobs ON jobs.id = metrics.job_id
                WHERE jobs.state IN ('running','pausing','canceling')""")}

    measurements = []
    rates = []
    stale = unavailable = 0
    for job in active:
        job_id = job["id"]
        raw = snapshots.get(job_id)
        item = {"job_id": job_id, "state": job["state"],
                "measurement_status": "unavailable", "objects_per_second": None,
                "estimated_remaining_seconds": None, "measurement_age_seconds": None,
                "checkpointed_objects": None, "remaining_objects": None,
                "recorded_at": None}
        try:
            if not isinstance(raw, str) or len(raw) > 16384:
                raise ValueError("invalid metrics snapshot")
            snapshot = json.loads(raw)
            if (not isinstance(snapshot, dict) or snapshot.get("schema") != METRICS_SCHEMA
                    or type(snapshot.get("job_id")) is not int
                    or snapshot.get("job_id") != job_id):
                raise ValueError("invalid metrics schema")
            age = _timestamp_age(snapshot.get("recorded_at"), now)
            completed = snapshot.get("checkpointed_objects")
            remaining = snapshot.get("remaining_objects")
            if (age is None or type(completed) is not int or completed < 0
                    or type(remaining) is not int or remaining < 0):
                raise ValueError("invalid metrics values")
            item.update({"measurement_age_seconds": int(age),
                         "checkpointed_objects": completed,
                         "remaining_objects": remaining,
                         "recorded_at": snapshot["recorded_at"]})
            if age > freshness_seconds:
                item["measurement_status"] = "stale"
                stale += 1
            else:
                rate = snapshot.get("objects_per_second")
                if rate is None:
                    item["measurement_status"] = "unmeasured"
                elif (type(rate) not in (int, float) or rate < 0
                      or rate > 2**63 - 1 or not math.isfinite(rate)):
                    raise ValueError("invalid throughput")
                else:
                    item["measurement_status"] = "fresh"
                    item["objects_per_second"] = rate
                    rates.append(rate)
                eta = snapshot.get("estimated_remaining_seconds")
                if (eta is None or (type(eta) in (int, float) and 0 <= eta <= 2**63 - 1
                                    and math.isfinite(eta))):
                    item["estimated_remaining_seconds"] = eta
        except (ValueError, TypeError, OverflowError, RecursionError):
            unavailable += 1
        measurements.append(item)

    return {
        "active_jobs": len(active),
        "measured_jobs": len(rates),
        "stale_measurements": stale,
        "unavailable_measurements": unavailable,
        "aggregate_objects_per_second": sum(rates) if rates else None,
        "jobs": measurements,
    }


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
            notify=mail_alerts, queue_depth_threshold=100, minimum_throughput=0.0):
    if (type(queue_depth_threshold) is not int
            or not 1 <= queue_depth_threshold <= 1_000_000):
        raise ValueError("Queue depth threshold must be between 1 and 1000000")
    if (type(minimum_throughput) not in (int, float)
            or not math.isfinite(minimum_throughput) or minimum_throughput < 0):
        raise ValueError("Minimum throughput must be finite and nonnegative")
    if database.resolve() == state_path.resolve():
        raise ValueError("Monitor state must not be the job database")
    lock_path = state_path.with_name(state_path.name + ".lock")
    if lock_path.resolve() == database.resolve():
        raise ValueError("Monitor lock must not be the job database")
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        previous = json.loads(state_path.read_text()) if state_path.exists() else {}
        now = clock()
        rows = read_jobs(database)
        queue_depth = sum(row["state"] == "queued" for row in rows)
        observed, alerts = assess(rows, previous.get("observed", {}), now, stall_seconds)
        if queue_depth > queue_depth_threshold:
            alerts["queue-depth"] = {
                "kind": "import-queue-depth",
                "queue_depth": queue_depth,
                "threshold": queue_depth_threshold,
            }

        worker_report = read_workers(database, now)
        has_work = queue_depth > 0 or any(row["state"] in ACTIVE for row in rows)
        if worker_report["status"] == "stale":
            worker = next(worker for worker in worker_report["workers"]
                          if worker["status"] != "stopped")
            alerts["worker-heartbeat:" + worker["worker_id"]] = {
                "kind": "import-worker-heartbeat-stale",
                "worker_id": worker["worker_id"],
                "heartbeat_age_seconds": worker["heartbeat_age_seconds"],
                "heartbeat_interval_seconds": worker["heartbeat_seconds"],
            }
        elif has_work and worker_report["status"] in ("unknown", "stopped"):
            alerts["worker-heartbeat:missing"] = {
                "kind": "import-worker-heartbeat-missing",
                "worker_status": worker_report["status"],
                "queued_jobs": queue_depth,
                "active_jobs": sum(row["state"] in ACTIVE for row in rows),
            }

        throughput = read_throughput(database, rows, now, stall_seconds)
        if minimum_throughput > 0:
            for measurement in throughput["jobs"]:
                rate = measurement["objects_per_second"]
                if (rate is not None and measurement["checkpointed_objects"] > 0
                        and rate < minimum_throughput):
                    key = "throughput:" + str(measurement["job_id"])
                    alerts[key] = {
                        "kind": "import-throughput-low",
                        "job_id": measurement["job_id"],
                        "objects_per_second": rate,
                        "minimum_objects_per_second": minimum_throughput,
                        "measurement_age_seconds": measurement["measurement_age_seconds"],
                    }

        # Notification credit is recipient-specific and retained only while
        # the same condition remains visible. Failed sends are retried.
        sent = set(previous.get("sent", [])) if previous.get("recipient") == recipient else set()
        sent.intersection_update(alerts)
        pending = [alert for key, alert in alerts.items() if key not in sent]
        report = {"queue_depth": queue_depth,
                  "queue_depth_threshold": queue_depth_threshold,
                  "worker_heartbeats": worker_report,
                  "throughput": throughput,
                  "minimum_throughput": minimum_throughput,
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
    parser.add_argument("--minimum-throughput", type=float, default=0.0,
                        help="Alert below this many completed objects per second; 0 disables")
    parser.add_argument("--recipient", help="Administrator mailbox via local sendmail")
    args = parser.parse_args(argv)
    if not 1 <= args.stall_seconds <= 604800:
        parser.error("Stall threshold must be between 1 and 604800 seconds")
    if not 1 <= args.queue_depth_threshold <= 1_000_000:
        parser.error("Queue depth threshold must be between 1 and 1000000")
    if (not math.isfinite(args.minimum_throughput) or args.minimum_throughput < 0
            or args.minimum_throughput > 1_000_000):
        parser.error("Minimum throughput must be finite and between 0 and 1000000")
    if args.recipient and not EMAIL.fullmatch(args.recipient):
        parser.error("Recipient must be a single mailbox address")
    try:
        return monitor(args.database, args.state, args.stall_seconds, args.recipient,
                       queue_depth_threshold=args.queue_depth_threshold,
                       minimum_throughput=args.minimum_throughput)
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, subprocess.SubprocessError) as exc:
        # Do not expose paths, email addresses, database contents, or MTA output.
        print("ALERT: import monitoring failed: " + type(exc).__name__, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
