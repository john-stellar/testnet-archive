#!/usr/bin/env python3
"""Run queued historical imports using the existing immutable collector."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import fcntl
import hashlib
import json
from pathlib import Path
import signal
import sqlite3
import time

import testnet_archive as archive
from collection_ingestion import collect_object
from import_jobs import (DEFAULT_LEASE_SECONDS, JobStore, MAX_WORKERS,
                         configure_processing_logs, run_next, run_parallel)
from job_resource_limits import ResourceLimits, run_bounded_object
from worker_health import run_with_health
from worker_registry import WorkerSession


def collect_locked(root, obj, max_bytes, max_decoded_bytes, *, parallel=False, resume=False, opener=None):
    """Coordinate publication with scheduled collection and full archive audits."""
    options = {"reuse_existing": True} if resume else {}
    if opener is not None:
        options["opener"] = opener
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".scheduled.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH if parallel else fcntl.LOCK_EX)
        if not parallel:
            collect_object(root, obj, max_bytes, max_decoded_bytes, **options)
            return
        # Fixed, stable lock stripes bound the number of files and serialize
        # matching reset-qualified keys across parallel worker processes.
        identity = json.dumps([obj["reset_date"], obj["object_key"]]).encode()
        stripe = hashlib.sha256(identity).hexdigest()[:2]
        with (root / (".worker-batch-" + stripe + ".lock")).open("a") as batch:
            fcntl.flock(batch, fcntl.LOCK_EX)
            collect_object(root, obj, max_bytes, max_decoded_bytes, **options)


class StopFlag:
    """A signal handler must not acquire a threading.Event's internal lock."""

    def __init__(self):
        self.requested = False
        self.heartbeat = None

    def set(self):
        self.requested = True

    def is_set(self):
        return self.requested or (self.heartbeat is not None and self.heartbeat.failed)

    def wait(self, seconds):
        deadline = time.monotonic() + seconds
        while not self.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(remaining, 1))


def serve(store, process_object, stop, poll_seconds, report, *, workers=1, resume_object=None, job_processor=None):
    """Drain available work; wait interruptibly when idle.

    Job failures are terminal queue records, not daemon failures. Errors
    accessing the queue or acquiring its lock propagate to the supervisor.
    """
    options = {"resume_object": resume_object} if resume_object is not None else {}
    if job_processor is not None:
        options["job_processor"] = job_processor
    while not stop.is_set():
        if workers == 1:
            result = run_next(store, process_object, stop_requested=stop.is_set, **options)
            results = [] if result is None else [result]
        else:
            results = run_parallel(store, process_object, workers, stop_requested=stop.is_set, **options)
        if not results:
            stop.wait(poll_seconds)
        for result in results:
            report(result)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--max-bytes", type=int, default=1024**3)
    parser.add_argument("--max-decoded-bytes", type=int, default=archive.DEFAULT_DECODED_LIMIT)
    parser.add_argument("--continuous", action="store_true",
                        help="Keep polling the persistent queue until stopped")
    parser.add_argument("--poll-seconds", type=int, default=5)
    parser.add_argument("--lease-seconds", type=int, default=DEFAULT_LEASE_SECONDS)
    parser.add_argument("--workers", type=int, default=1,
                        help="Maximum simultaneous jobs in continuous mode (1-32)")
    parser.add_argument("--heartbeat-seconds", type=int, default=10)
    defaults = ResourceLimits()
    parser.add_argument("--job-memory-bytes", type=int, default=defaults.memory_bytes)
    parser.add_argument("--job-disk-bytes", type=int, default=defaults.disk_bytes)
    parser.add_argument("--job-network-bytes", type=int, default=defaults.network_bytes)
    parser.add_argument("--job-runtime-seconds", type=int, default=defaults.runtime_seconds)
    args = parser.parse_args(argv)
    if not 1 <= args.heartbeat_seconds <= 300:
        parser.error("Heartbeat interval must be between 1 and 300 seconds")
    if not 1 <= args.workers <= MAX_WORKERS or (args.workers != 1 and not args.continuous):
        parser.error("Workers must be between 1 and 32; multiple workers require --continuous")
    if not 1 <= args.poll_seconds <= 300:
        parser.error("Poll interval must be between 1 and 300 seconds")
    if args.max_bytes <= 0 or args.max_decoded_bytes < 12:
        parser.error("Invalid object size limits")
    try:
        limits = ResourceLimits(args.job_memory_bytes, args.job_disk_bytes,
                                args.job_network_bytes, args.job_runtime_seconds)
    except ValueError as exc:
        parser.error(str(exc))
    root = args.archive.resolve()
    if not 1 <= args.lease_seconds <= 86400:
        parser.error("Lease duration must be between 1 and 86400 seconds")
    store = JobStore(args.database, lease_seconds=args.lease_seconds)
    if not store.database.parent.is_dir():
        parser.error("Job database parent directory must exist")

    def process(obj):
        if args.workers == 1:
            collect_locked(root, obj, args.max_bytes, args.max_decoded_bytes)
        else:
            collect_locked(root, obj, args.max_bytes, args.max_decoded_bytes, parallel=True)

    def resume(obj):
        collect_locked(root, obj, args.max_bytes, args.max_decoded_bytes,
                       parallel=args.workers != 1, resume=True)

    def bounded(job_id, token, obj, retry):
        run_bounded_object(store, job_id, token, root, obj, args.max_bytes,
                           args.max_decoded_bytes, limits, parallel=args.workers != 1,
                           resume=retry)

    try:
        if args.continuous:
            stop = StopFlag()

            def request_stop(signum, frame):
                stop.set()

            previous = {sig: signal.signal(sig, request_stop)
                        for sig in (signal.SIGTERM, signal.SIGINT)}
            try:
                with WorkerSession(store, args.heartbeat_seconds) as session:
                    stop.heartbeat = session
                    options = {"resume_object": resume, "job_processor": bounded}
                    if args.workers != 1:
                        options["workers"] = args.workers
                    run_with_health(lambda: serve(
                        store, process, stop, args.poll_seconds,
                        lambda job: print(json.dumps(job), flush=True), **options))
            finally:
                for sig, handler in previous.items():
                    signal.signal(sig, handler)
            return 0
        with WorkerSession(store, args.heartbeat_seconds) as session:
            result = run_next(store, process, stop_requested=lambda: session.failed,
                              resume_object=resume, job_processor=bounded)
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        parser.exit(1, "Import worker unavailable or already running\n")
    print(json.dumps(result))
    return int(result is not None and result["state"] == "failed")


if __name__ == "__main__":
    configure_processing_logs()
    raise SystemExit(main())
