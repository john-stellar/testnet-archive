"""Claim-scoped processing measurements without source identifiers or credentials."""

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import math
import resource
import sys
import time
import uuid

_active = ContextVar("import_job_metrics", default=None)


def record_received(size):
    """Count object response payload bytes, including unsuccessful attempts."""
    metrics = _active.get()
    if metrics is not None:
        metrics.received_bytes += size


def peak_rss_bytes(usage):
    # Linux reports KiB; macOS reports bytes. Do not guess elsewhere.
    return (usage.ru_maxrss * 1024 if sys.platform.startswith("linux") else
            usage.ru_maxrss if sys.platform == "darwin" else None)


class PayloadCounter:
    def __init__(self):
        self.received_bytes = 0


@contextmanager
def capture_child(stream):
    """Report only allowlisted measurements, even after collector exceptions."""
    counter = PayloadCounter()
    token = _active.set(counter)
    try:
        yield
    finally:
        _active.reset(token)
        usage = resource.getrusage(resource.RUSAGE_SELF)
        print(json.dumps({
            "received_payload_bytes": counter.received_bytes,
            "cpu_seconds": usage.ru_utime + usage.ru_stime,
            "fs_input_blocks": usage.ru_inblock,
            "fs_output_blocks": usage.ru_oublock,
            "peak_rss_bytes": peak_rss_bytes(usage),
        }, allow_nan=False), file=stream, flush=True)


def record_child_report(output):
    """Merge a bounded collector report into the active coordinator claim."""
    metrics = _active.get()
    if not isinstance(metrics, JobMetrics):
        return
    metrics.child_attempts += 1
    try:
        if not isinstance(output, str) or len(output) > 4096:
            return
        report = json.loads(output)
        if not isinstance(report, dict) or set(report) != {
            "received_payload_bytes", "cpu_seconds", "fs_input_blocks",
            "fs_output_blocks", "peak_rss_bytes"
        }:
            return
        fields = ("received_payload_bytes", "fs_input_blocks", "fs_output_blocks")
        if any(type(report[key]) is not int or not 0 <= report[key] <= 2**63 - 1
               for key in fields):
            return
        cpu, rss = report["cpu_seconds"], report["peak_rss_bytes"]
        if (type(cpu) not in (int, float) or not 0 <= cpu <= 2**63 - 1
                or not math.isfinite(cpu) or
                (rss is not None and (type(rss) is not int or not 0 <= rss <= 2**63 - 1))):
            return
    except (ValueError, TypeError, OverflowError, RecursionError):
        return
    metrics.child_reports += 1
    metrics.received_bytes += report["received_payload_bytes"]
    metrics.child_cpu_seconds += cpu
    metrics.child_fs_input_blocks += report["fs_input_blocks"]
    metrics.child_fs_output_blocks += report["fs_output_blocks"]
    if rss is not None:
        metrics.child_peak_rss_bytes = max(metrics.child_peak_rss_bytes or 0, rss)
    else:
        metrics.child_rss_complete = False


class JobMetrics:
    def __init__(self, job, *, clock=time.monotonic, claim_id=None):
        self.clock = clock
        self.started = clock()
        self.claim_id = claim_id or uuid.uuid4().hex
        self.claim_started_at_utc = datetime.now(timezone.utc).isoformat()
        self.cpu_started = time.thread_time()
        self.initial_cursor = job["next_object"]
        self.received_bytes = 0
        self.checkpointed_bytes = 0
        self.child_attempts = 0
        self.child_reports = 0
        self.child_cpu_seconds = 0.0
        self.child_fs_input_blocks = 0
        self.child_fs_output_blocks = 0
        self.child_peak_rss_bytes = None
        self.child_rss_complete = True
        self.thread_usage = getattr(resource, "RUSAGE_THREAD", None)
        self.io_started = (resource.getrusage(self.thread_usage)
                           if self.thread_usage is not None else None)

    def __enter__(self):
        self.token = _active.set(self)
        return self

    def __exit__(self, *exc):
        _active.reset(self.token)

    def checkpoint(self, obj):
        # This is listed compressed size, not actual network or disk usage.
        size = obj.get("size_bytes") if isinstance(obj, dict) else None
        if type(size) is int and size >= 0:
            self.checkpointed_bytes += size

    def snapshot(self, job):
        elapsed = max(0.0, self.clock() - self.started)
        completed = job["next_object"] - self.initial_cursor
        remaining = job["total_objects"] - job["next_object"]
        rate = completed / elapsed if elapsed > 0 else None
        eta = (0.0 if job["state"] == "completed" else
               remaining / rate if job["state"] == "running" and rate else None)
        io = (resource.getrusage(self.thread_usage)
              if self.thread_usage is not None else None)
        peak = peak_rss_bytes(resource.getrusage(resource.RUSAGE_SELF))
        reports_complete = self.child_attempts == self.child_reports
        child_available = self.child_attempts > 0 and reports_complete
        return {
            "schema": "stellar-testnet-job-metrics-v1",
            "job_id": job["id"],
            "state": job["state"],
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "claim_id": self.claim_id,
            "claim_started_at_utc": self.claim_started_at_utc,
            "claim_start_object": self.initial_cursor,
            "checkpointed_objects": completed,
            "remaining_objects": remaining,
            "elapsed_seconds": elapsed,
            "objects_per_second": rate,
            "estimated_remaining_seconds": eta,
            "checkpointed_listed_bytes": self.checkpointed_bytes,
            "received_payload_bytes": self.received_bytes if reports_complete else None,
            "child_attempts": self.child_attempts,
            "child_reports": self.child_reports,
            "child_cpu_seconds": self.child_cpu_seconds if child_available else None,
            "child_fs_input_blocks": self.child_fs_input_blocks if child_available else None,
            "child_fs_output_blocks": self.child_fs_output_blocks if child_available else None,
            "child_peak_rss_bytes": (self.child_peak_rss_bytes
                                     if child_available and self.child_rss_complete else None),
            "thread_cpu_seconds": max(0.0, time.thread_time() - self.cpu_started),
            "thread_fs_input_blocks": (max(0, io.ru_inblock - self.io_started.ru_inblock)
                                       if io is not None else None),
            "thread_fs_output_blocks": (max(0, io.ru_oublock - self.io_started.ru_oublock)
                                        if io is not None else None),
            "process_peak_rss_bytes": peak,
        }
