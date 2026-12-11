"""Persist bounded object-storage observations and forecast quota exhaustion."""

import fcntl
import json
import math
import os
from pathlib import Path
import tempfile
import time

SECONDS_PER_DAY = 24 * 60 * 60
SAMPLE_INTERVAL_SECONDS = 60 * 60
HISTORY_DAYS = 90
HISTORY_SECONDS = HISTORY_DAYS * SECONDS_PER_DAY


def _positive_integer(value, name, maximum):
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(name + " must be an integer from 1 to " + str(maximum))
    return value


def _read_samples(path):
    if path.is_symlink():
        raise ValueError("Growth state must not be a symbolic link")
    try:
        with path.open("r", encoding="utf-8") as source:
            state = json.load(source)
    except FileNotFoundError:
        return []
    if (not isinstance(state, dict) or type(state.get("version")) is not int
            or state["version"] != 1 or set(state) != {"version", "samples"}
            or not isinstance(state["samples"], list)):
        raise ValueError("Invalid object-storage growth state")
    samples = []
    for sample in state["samples"]:
        if not isinstance(sample, dict) or set(sample) != {"observed_at", "retained_bytes"}:
            raise ValueError("Invalid object-storage growth sample")
        observed_at = sample["observed_at"]
        retained_bytes = sample["retained_bytes"]
        if (isinstance(observed_at, bool) or not isinstance(observed_at, (int, float))
                or not math.isfinite(observed_at) or observed_at < 0
                or type(retained_bytes) is not int or retained_bytes < 0):
            raise ValueError("Invalid object-storage growth sample")
        if samples and (observed_at <= samples[-1]["observed_at"]
                        or observed_at - samples[-1]["observed_at"] < SAMPLE_INTERVAL_SECONDS):
            raise ValueError("Object-storage growth samples are not hourly and ordered")
        samples.append({"observed_at": observed_at, "retained_bytes": retained_bytes})
    return samples


def _save_samples(path, samples):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=path.parent,
                prefix="." + path.name + ".", delete=False) as output:
            temporary = Path(output.name)
            os.fchmod(output.fileno(), 0o600)
            json.dump({"version": 1, "samples": samples}, output,
                      sort_keys=True, separators=(",", ":"))
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def observe_growth(state_path, retained_bytes, quota_bytes, *, window_hours=24,
                   warning_days=30, critical_days=7, clock=time.time):
    """Record a private sample and report growth against a complete time window.

    The history contains at most one sample per hour for 90 days. A forecast is
    withheld until a sample at least window_hours old is available.
    """
    path = Path(state_path)
    if type(retained_bytes) is not int or retained_bytes < 0:
        raise ValueError("retained_bytes must be a nonnegative integer")
    if type(quota_bytes) is not int or quota_bytes < 0:
        raise ValueError("quota_bytes must be a nonnegative integer")
    window_hours = _positive_integer(window_hours, "window_hours", HISTORY_DAYS * 24)
    warning_days = _positive_integer(warning_days, "warning_days", 3650)
    critical_days = _positive_integer(critical_days, "critical_days", warning_days)
    now = clock()
    if (isinstance(now, bool) or not isinstance(now, (int, float))
            or not math.isfinite(now) or now < 0):
        raise ValueError("Clock must return a finite nonnegative timestamp")
    if not path.name or path.is_symlink():
        raise ValueError("Invalid object-storage growth state path")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock_path = path.with_name(path.name + ".lock")
    if lock_path.is_symlink():
        raise ValueError("Growth lock must not be a symbolic link")
    flags = os.O_CREAT | os.O_RDWR
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    lock_fd = os.open(lock_path, flags, 0o600)
    try:
        os.fchmod(lock_fd, 0o600)
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        samples = _read_samples(path)
        if samples and now < samples[-1]["observed_at"]:
            raise ValueError("Clock moved backwards relative to growth history")
        current = {"observed_at": float(now), "retained_bytes": retained_bytes}
        if not samples or now - samples[-1]["observed_at"] >= SAMPLE_INTERVAL_SECONDS:
            samples.append(current)

        cutoff = now - window_hours * 60 * 60
        baseline = next((sample for sample in reversed(samples)
                         if sample["observed_at"] <= cutoff), None)
        growth_bytes = growth_percent = growth_per_day = projected_days = None
        alerts = []
        if baseline is not None:
            elapsed = now - baseline["observed_at"]
            growth_bytes = retained_bytes - baseline["retained_bytes"]
            if baseline["retained_bytes"] == 0:
                growth_percent = None
            else:
                growth_percent = round(
                    growth_bytes * 100 / baseline["retained_bytes"], 2)
            raw_growth_per_day = growth_bytes * SECONDS_PER_DAY / elapsed
            growth_per_day = round(raw_growth_per_day, 2)
            if raw_growth_per_day > 0:
                remaining = max(0, quota_bytes - retained_bytes)
                raw_projected_days = remaining / raw_growth_per_day
                projected_days = round(raw_projected_days, 2)
                if raw_projected_days <= warning_days:
                    alerts.append({
                        "kind": "projected-storage-quota",
                        "severity": ("critical" if raw_projected_days <= critical_days
                                     else "warning"),
                        "projected_days_to_quota": projected_days,
                        "warning_days": warning_days,
                        "critical_days": critical_days,
                    })

        retention_cutoff = now - HISTORY_SECONDS
        older = [sample for sample in samples if sample["observed_at"] < retention_cutoff]
        recent = [sample for sample in samples if sample["observed_at"] >= retention_cutoff]
        if older:
            recent.insert(0, older[-1])
        _save_samples(path, recent)
        return {
            "window_hours": window_hours,
            "history_days": HISTORY_DAYS,
            "history_ready": baseline is not None,
            "observed_at": float(now),
            "baseline_observed_at": None if baseline is None else baseline["observed_at"],
            "retained_bytes": retained_bytes,
            "baseline_retained_bytes": None if baseline is None else baseline["retained_bytes"],
            "growth_bytes": growth_bytes,
            "growth_percent": growth_percent,
            "growth_bytes_per_day": growth_per_day,
            "projected_days_to_quota": projected_days,
            "alerts": alerts,
        }
    finally:
        os.close(lock_fd)
