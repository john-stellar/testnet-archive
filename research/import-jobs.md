# Import job controls

Set `TESTNET_ARCHIVE_IMPORT_JOBS_DATABASE` in the administrator service to a
dedicated persistent SQLite database (the parent directory must already exist).
When unset, job routes remain disabled. Use the existing administrator bearer
authentication and browser CSRF protections for every request.

- GET /admin/imports/jobs lists up to 100 recent jobs, newest first.
- POST /admin/imports/jobs accepts JSON with the confirmed `scan_id` and
  reset-qualified `ranges` from the existing resolution endpoint. The server
  resolves the selection again, applies its limits, rejects stale scans and
  empty plans, and stores the exact listed objects in FIFO order.
- GET /admin/imports/jobs/ID reads state and completed whole-object count
  (`next_object`).
- POST /admin/imports/jobs/ID/pause, /resume, and /cancel request a state
  transition. Invalid transitions return HTTP 409. GET does not mutate jobs.

Run one queued job on the persistent archive host:

    python tools/import-job-worker.py --database /path/to/jobs.sqlite --archive /path/to/archive

Invoke again to process the next queued job. The worker uses the existing
immutable collector and verifies previously retained batches before reuse.
Only one cooperating worker can own a database at a time. Pause and cancellation
are cooperative: a running object may finish before the worker stops; already
published objects are never deleted by these controls. Resuming a paused job
requeues it, preserving its checkpoint. A crashed worker can be restarted;
an orphaned collector reservation still requires the existing manual recovery
procedure. Failed and canceled jobs are terminal; a new selection can be queued.
No worker is started automatically by an HTTP request. Partial upstream coverage
remains partial: only listed objects are queued, not missing ledger ranges.
