"""Capacity quotas and storage-cost alerts for an ObjectStorage namespace."""

from dataclasses import dataclass
from fractions import Fraction
import tempfile
from threading import Lock

if __package__:
    from .import_budget import amount, cents, GB
    from .object_storage import COPY_BUFFER, validate_key
else:
    from import_budget import amount, cents, GB
    from object_storage import COPY_BUFFER, validate_key

SPOOL_BYTES = 8 * 1024 * 1024


class StorageQuotaExceeded(ValueError):
    """A proposed object would exceed the configured retained-byte quota."""


def _nonnegative_integer(value, name):
    if type(value) is not int or value < 0:
        raise ValueError(name + " must be a nonnegative integer")
    return value


@dataclass(frozen=True)
class StoragePolicy:
    max_bytes: int
    monthly_budget_usd: str
    monthly_usd_per_gb: str
    warning_percent: int = 80

    def __post_init__(self):
        _nonnegative_integer(self.max_bytes, "max_bytes")
        if type(self.warning_percent) is not int or not 1 <= self.warning_percent <= 100:
            raise ValueError("warning_percent must be an integer from 1 to 100")
        budget = amount(self.monthly_budget_usd, "monthly_budget_usd")
        if (budget * 100).denominator != 1:
            raise ValueError("monthly_budget_usd must specify whole cents")
        amount(self.monthly_usd_per_gb, "monthly_usd_per_gb")


def usage(storage):
    """Count complete listings; errors and duplicate keys fail closed."""
    total = 0
    seen = set()
    for entry in storage.list():
        key = validate_key(entry.key)
        if key in seen:
            raise ValueError("Duplicate object in storage listing")
        seen.add(key)
        total += _nonnegative_integer(entry.size_bytes, "object size")
    return total, len(seen)


def _alert(alerts, kind, observed, limit, warning_percent):
    if observed >= limit:
        alerts.append({"kind": kind, "severity": "critical"})
    elif observed * 100 >= limit * warning_percent:
        alerts.append({"kind": kind, "severity": "warning"})


def assess(storage, policy, *, month_to_date_usd=None):
    """Report observed bytes and separate estimated and reported USD charges."""
    total, count = usage(storage)
    budget = amount(policy.monthly_budget_usd, "monthly_budget_usd")
    projected = Fraction(total, GB) * amount(policy.monthly_usd_per_gb, "monthly_usd_per_gb")
    billed = None if month_to_date_usd is None else amount(month_to_date_usd, "month_to_date_usd")
    alerts = []
    _alert(alerts, "storage-quota", total, policy.max_bytes, policy.warning_percent)
    _alert(alerts, "estimated-monthly-storage-cost", projected, budget, policy.warning_percent)
    if billed is not None:
        _alert(alerts, "reported-month-to-date-cost", billed, budget, policy.warning_percent)
    return {
        "retained_bytes": total,
        "object_count": count,
        "quota_bytes": policy.max_bytes,
        "remaining_bytes": max(0, policy.max_bytes - total),
        "warning_percent": policy.warning_percent,
        "monthly_budget_usd": cents(budget),
        "monthly_storage_estimate_usd": cents(projected),
        "monthly_usd_per_decimal_gb": policy.monthly_usd_per_gb,
        "reported_month_to_date_usd": None if billed is None else cents(billed),
        "alerts": alerts,
        "scope": "Current listed objects only; storage estimate assumes constant capacity. "
                 "Excludes request, transfer, version, tax, and other provider charges. "
                 "Reported spend is optional operator-supplied data, not a billing API.",
    }


class QuotaObjectStorage:
    """Enforce a logical byte cap for a single exclusively controlled writer.

    All writers to this namespace must use one instance, or an external lock
    must serialize writes across instances/processes. The provider must return
    complete, up-to-date listings. This cannot enforce a distributed quota.
    """

    def __init__(self, storage, max_bytes):
        self.storage = storage
        self.max_bytes = _nonnegative_integer(max_bytes, "max_bytes")
        self._lock = Lock()

    def head(self, key):
        return self.storage.head(key)

    def open(self, key):
        return self.storage.open(key)

    def list(self, prefix=""):
        return self.storage.list(prefix)

    def put(self, key, source):
        validate_key(key)
        with self._lock:
            try:
                self.storage.head(key)
            except FileNotFoundError:
                pass
            else:
                raise FileExistsError(key)
            total, _ = usage(self.storage)
            remaining = self.max_bytes - total
            if remaining < 0:
                raise StorageQuotaExceeded("Storage quota already exceeded")
            with tempfile.SpooledTemporaryFile(max_size=SPOOL_BYTES, mode="w+b") as stage:
                size = 0
                while True:
                    chunk = source.read(min(COPY_BUFFER, remaining - size + 1))
                    if not isinstance(chunk, bytes):
                        raise TypeError("Object source must return bytes")
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > remaining:
                        raise StorageQuotaExceeded("Object would exceed storage quota")
                    stage.write(chunk)
                stage.seek(0)
                return self.storage.put(key, stage)
