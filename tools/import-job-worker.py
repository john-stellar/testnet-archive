#!/usr/bin/env python3
"""Run queued historical imports using the existing immutable collector."""

import argparse
import fcntl
import json
from pathlib import Path
import signal
import time

import testnet_archive as archive
from import_jobs import JobStore, run_next

def collect_object(root, obj, max_bytes, max_decoded_bytes, opener=archive.request):
    reset, key, size = obj["reset_date"], obj["object_key"], obj["size_bytes"]
    prefix = archive.PREFIX + reset + "/"
    if not key.startswith(prefix) or not 0 < size <= max_bytes:
        raise ValueError("Invalid source object or size limit exceeded")
    relative = key[len(prefix):]
    _, first, last = archive.object_key(reset, relative)
    if (first, last) != (obj["first_ledger"], obj["last_ledger"]):
        raise ValueError("Source object bounds changed")
    archive.collect(reset, relative, root, max_bytes, opener,
                    max_decoded_bytes=max_decoded_bytes, recheck_existing=True,
                    expected_size=size)


def collect_locked(root, obj, max_bytes, max_decoded_bytes):
    """Coordinate publication with scheduled collection and full archive audits."""
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".scheduled.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        collect_object(root, obj, max_bytes, max_decoded_bytes)


class StopFlag:
    """A signal handler must not acquire a threading.Event's internal lock."""

    def __init__(self):
        self.requested = False

    def set(self):
        self.requested = True

    def is_set(self):
        return self.requested

    def wait(self, seconds):
        deadline = time.monotonic() + seconds
        while not self.requested:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(remaining, 1))


def serve(store, process_object, stop, poll_seconds, report):
    """Drain available work; wait interruptibly when idle.

    Job failures are terminal queue records, not daemon failures. Errors
    accessing the queue or acquiring its lock propagate to the supervisor.
    """
    while not stop.is_set():
        result = run_next(store, process_object, stop_requested=stop.is_set)
        if result is None:
            stop.wait(poll_seconds)
        else:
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
    args = parser.parse_args(argv)
    if not 1 <= args.poll_seconds <= 300:
        parser.error("Poll interval must be between 1 and 300 seconds")
    if args.max_bytes <= 0 or args.max_decoded_bytes < 12:
        parser.error("Invalid object size limits")
    root = args.archive.resolve()
    store = JobStore(args.database)
    if not store.database.parent.is_dir():
        parser.error("Job database parent directory must exist")

    def process(obj):
        collect_locked(root, obj, args.max_bytes, args.max_decoded_bytes)

    try:
        if args.continuous:
            stop = StopFlag()

            def request_stop(signum, frame):
                stop.set()

            previous = {sig: signal.signal(sig, request_stop)
                        for sig in (signal.SIGTERM, signal.SIGINT)}
            try:
                serve(store, process, stop, args.poll_seconds,
                      lambda job: print(json.dumps(job), flush=True))
            finally:
                for sig, handler in previous.items():
                    signal.signal(sig, handler)
            return 0
        result = run_next(store, process)
    except (OSError, ValueError):
        parser.exit(1, "Import worker unavailable or already running\n")
    print(json.dumps(result))
    return int(result is not None and result["state"] == "failed")


if __name__ == "__main__":
    raise SystemExit(main())
