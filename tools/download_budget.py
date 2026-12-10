"""Process-local resource budgets for public archive downloads."""

from threading import BoundedSemaphore, Lock
from time import monotonic

WINDOW_SECONDS = 60
REQUEST_BURST = 120
BYTE_BURST = 2 * 1024 * 1024 * 1024
MAX_ACTIVE_DOWNLOADS = 2


class DownloadBudget:
    """Bound admission and verification work without retaining client identities."""

    def __init__(self, *, requests=REQUEST_BURST, bytes_per_window=BYTE_BURST,
                 active=MAX_ACTIVE_DOWNLOADS, clock=monotonic):
        self._clock = clock
        self._lock = Lock()
        self._slots = BoundedSemaphore(active)
        self._limits = (requests, bytes_per_window)
        self._tokens = list(self._limits)
        self._updated = clock()

    def _take(self, index, amount):
        with self._lock:
            now = self._clock()
            elapsed = max(0, now - self._updated)
            self._updated = max(now, self._updated)
            for i, limit in enumerate(self._limits):
                self._tokens[i] = min(limit, self._tokens[i] +
                                      elapsed * limit / WINDOW_SECONDS)
            if amount > self._tokens[index]:
                return False
            self._tokens[index] -= amount
            return True

    def allow_request(self):
        return self._take(0, 1)

    def reserve_bytes(self, size):
        # Charge the full verification workload, not only the response range.
        if type(size) is not int or size <= 0:
            raise ValueError("Expected positive artifact size")
        return self._take(1, size)

    def acquire(self):
        return self._slots.acquire(blocking=False)

    def release(self):
        self._slots.release()
