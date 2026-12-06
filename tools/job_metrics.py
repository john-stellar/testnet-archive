"""Claim-scoped processing measurements without source identifiers or credentials."""

from contextvars import ContextVar
from datetime import datetime, timezone
import resource
import sys
import time

_active = ContextVar("import_job_metrics", default=None)


def record_received(size):
    """Count object response payload bytes, including unsuccessful attempts."""
    metrics = _active.get()
    if metrics is not None:
        metrics.received_bytes += size


class JobMetrics:
    def __init__(self, job, *, clock=time.monotonic):
        self.clock = clock
        self.started = clock()
        self.cpu_started = time.thread_time()
        self.initial_cursor = job["next_object"]
        self.received_bytes = 0
        self.checkpointed_bytes = 0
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
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # Linux reports KiB; macOS reports bytes. Do not guess elsewhere.
        peak = rss * 1024 if sys.platform.startswith("linux") else (
            rss if sys.platform == "darwin" else None)
        return {
            "schema": "stellar-testnet-job-metrics-v1",
            "job_id": job["id"],
            "state": job["state"],
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "claim_start_object": self.initial_cursor,
            "checkpointed_objects": completed,
            "remaining_objects": remaining,
            "elapsed_seconds": elapsed,
            "objects_per_second": rate,
            "estimated_remaining_seconds": eta,
            "checkpointed_listed_bytes": self.checkpointed_bytes,
            "received_payload_bytes": self.received_bytes,
            "thread_cpu_seconds": max(0.0, time.thread_time() - self.cpu_started),
            "thread_fs_input_blocks": (max(0, io.ru_inblock - self.io_started.ru_inblock)
                                       if io is not None else None),
            "thread_fs_output_blocks": (max(0, io.ru_oublock - self.io_started.ru_oublock)
                                        if io is not None else None),
            "process_peak_rss_bytes": peak,
        }
