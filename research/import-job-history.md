# Import job history

Each invocation of the resumable bulk collector records a distinct job in a private SQLite database before contacting the source. By default the file is `.import-history.sqlite3` inside the destination archive; set `TESTNET_ARCHIVE_IMPORT_HISTORY_DB` to the same absolute, operator-controlled private file on the collector and administrator service to aggregate attempts across archive roots and expose them to the administrator. Keep the database and its sidecars outside any publicly served directory.

The authenticated read-only GET endpoint `/admin/imports/history` returns jobs newest first. Filter with `status=running|completed|failed|interrupted`, search by job-ID substring, requested reset date (or `all`), or UTC start-date substring using `q`, and use `limit` (1–500, default 100) and the returned `next_before` as the next request's `before`. No history is created by reads; unavailable storage returns 503. The administrator dashboard links to the endpoint.

Successful, partially failed, and interrupted attempts remain distinct, including repeat attempts that reuse verified backups. Counts are null when a collector did not return a final report; a process killed without cleanup leaves a running row whose outcome is unknown. No exception text, source credentials, or local archive path is stored. History begins with deployment; existing backups are not evidence of historical job attempts.

## Queued imports

The separate authenticated GET endpoint `/admin/imports/history/queued` reads the persistent queue directly from `TESTNET_ARCHIVE_IMPORT_JOBS_DATABASE`, so every queued job is searchable even after cancellation, completion, failure, or pause. It uses the same cursor and limit, accepts every queue state as `status`, and matches literal job ID, source scan ID, or a selected reset date with `q`. Returned rows include the current persisted state and whole-object checkpoint counts; the queue does not yet store creation timestamps. No write or worker launch occurs during either search. The existing job controls and their responses are unchanged.

The bulk history and queue history are separate because a bulk invocation and a queued selection have different identifiers and lifecycle semantics. Neither records hypothetical preflight plans or separate scheduled maintenance.

## Failed batch queue

The administrator dashboard links to the read-only GET endpoint
`/admin/imports/failed-batches`. It lists the individual batch at the durable
cursor of each terminal failed queued import, newest job first. The response
contains the job ID, source scan ID, zero-based object index, and selected
source batch metadata. It does not include exception messages, lease tokens,
local paths, or subsequent unattempted objects. Repeated failures in separate
jobs remain separate observations, including across worker restarts.

Search by job ID, scan ID, failed object's reset date, or object key using
`q`; use `limit` (1–500) and `next_before` for pagination. Reading the queue
never retries or modifies a job. This view is limited to queued import workers;
bulk collector history remains available separately.
