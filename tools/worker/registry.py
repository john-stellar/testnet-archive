"""Private, durable worker registrations for the active import job store."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import json
import sqlite3
import threading
from pathlib import Path
from uuid import uuid4

NOW = "CAST(strftime('%s', 'now') AS INTEGER)"
SCHEMA = """
CREATE TABLE IF NOT EXISTS import_workers (
    worker_id TEXT PRIMARY KEY NOT NULL
        CHECK(length(worker_id) = 32 AND worker_id NOT GLOB '*[^0-9a-f]*'),
    heartbeat_seconds INTEGER NOT NULL CHECK(heartbeat_seconds BETWEEN 1 AND 300),
    registered_at INTEGER NOT NULL CHECK(registered_at >= 0),
    heartbeat_at INTEGER NOT NULL CHECK(heartbeat_at >= registered_at),
    stopped_at INTEGER CHECK(stopped_at >= heartbeat_at)
)
"""


class WorkerRegistry:
    """Use the same durable SQLite store and short transactions as the queue."""

    def __init__(self, store):
        self.store = store

    def register(self, heartbeat_seconds=10):
        if type(heartbeat_seconds) is not int or not 1 <= heartbeat_seconds <= 300:
            raise ValueError("Heartbeat interval must be between 1 and 300 seconds")
        worker_id = uuid4().hex
        with self.store.connection(write=True) as db:
            db.execute(SCHEMA)
            db.execute(f"""INSERT INTO import_workers
                (worker_id, heartbeat_seconds, registered_at, heartbeat_at)
                VALUES (?, ?, {NOW}, {NOW})""", (worker_id, heartbeat_seconds))
        return worker_id

    def pulse(self, worker_id):
        with self.store.connection(write=True) as db:
            changed = db.execute(f"""UPDATE import_workers
                SET heartbeat_at = max(heartbeat_at, {NOW})
                WHERE worker_id = ? AND stopped_at IS NULL""", (worker_id,))
            if changed.rowcount != 1:
                raise RuntimeError("Worker is not registered or has stopped")

    def stop(self, worker_id):
        with self.store.connection(write=True) as db:
            changed = db.execute(f"""UPDATE import_workers
                SET stopped_at = max(heartbeat_at, {NOW})
                WHERE worker_id = ? AND stopped_at IS NULL""", (worker_id,))
            if changed.rowcount != 1:
                raise RuntimeError("Worker is not registered or has stopped")

    def list(self, limit=100):
        """Observe liveness without writing or acquiring queue ownership."""
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("Worker limit must be between 1 and 1000")
        if not self.store.database.exists():
            return []
        with self.store.connection() as db:
            exists = db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' "
                                "AND name = 'import_workers'").fetchone()
            if not exists:
                return []
            return [dict(row) for row in db.execute(f"""
                SELECT worker_id, heartbeat_seconds, registered_at, heartbeat_at,
                    stopped_at, CASE
                    WHEN stopped_at IS NOT NULL THEN 'stopped'
                    WHEN {NOW} - heartbeat_at >= 3 * heartbeat_seconds THEN 'stale'
                    ELSE 'online' END AS status
                FROM import_workers ORDER BY registered_at DESC, worker_id
                LIMIT ?""", (limit,))]


class WorkerSession:
    """Register one process invocation and pulse even during slow object I/O."""

    def __init__(self, store, heartbeat_seconds=10):
        self.registry = WorkerRegistry(store)
        self.interval = heartbeat_seconds
        self.worker_id = None
        self._stop = threading.Event()
        self._thread = None
        self._failure = None

    def _heartbeat(self):
        while not self._stop.wait(self.interval):
            try:
                self.registry.pulse(self.worker_id)
            except Exception as error:
                # Propagate registry failures to the supervising worker instead
                # of silently reporting healthy liveness indefinitely.
                self._failure = error
                return

    @property
    def failed(self):
        return self._failure is not None

    def check(self):
        if self._failure is not None:
            raise RuntimeError("Worker heartbeat failed") from self._failure

    def __enter__(self):
        if self.worker_id is not None:
            raise RuntimeError("Worker session cannot be reused")
        self.worker_id = self.registry.register(self.interval)
        self._thread = threading.Thread(target=self._heartbeat, daemon=True,
                                        name="import-worker-heartbeat")
        try:
            self._thread.start()
        except BaseException:
            self.registry.stop(self.worker_id)
            raise
        return self

    def __exit__(self, exc_type, exc, traceback):
        self._stop.set()
        self._thread.join()
        try:
            self.registry.stop(self.worker_id)
        except (OSError, RuntimeError, sqlite3.Error):
            if exc_type is None:
                raise
        if exc_type is None:
            self.check()


def main(argv=None):
    """Operator-only inspection; never creates an absent queue database."""
    if __package__:
        from .import_jobs import JobStore
    else:
        from import_jobs import JobStore

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args(argv)
    try:
        print(json.dumps({"workers": WorkerRegistry(JobStore(args.database)).list(args.limit)}))
    except (OSError, ValueError, sqlite3.Error):
        parser.exit(1, "Worker registry unavailable\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
