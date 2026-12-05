# Import job history

Each invocation of the resumable bulk collector records a distinct job in a private SQLite database before contacting the source. By default the file is `.import-history.sqlite3` inside the destination archive; set `TESTNET_ARCHIVE_IMPORT_HISTORY_DB` to the same absolute, operator-controlled private file on the collector and administrator service to aggregate attempts across archive roots and expose them to the administrator. Keep the database and its sidecars outside any publicly served directory.

The authenticated read-only GET endpoint `/admin/imports/history` returns jobs newest first. Filter with `status=running|completed|failed|interrupted`, search by job-ID substring, requested reset date (or `all`), or UTC start-date substring using `q`, and use `limit` (1–500, default 100) and the returned `next_before` as the next request's `before`. No history is created by reads; unavailable storage returns 503. The administrator dashboard links to the endpoint.

Successful, partially failed, and interrupted attempts remain distinct, including repeat attempts that reuse verified backups. Counts are null when a collector did not return a final report; a process killed without cleanup leaves a running row whose outcome is unknown. No exception text, source credentials, or local archive path is stored. History begins with deployment; existing backups are not evidence of historical job attempts.

This records actual bulk collection, not hypothetical preflight plans or the separate scheduled maintenance collector. A future queued import executor must connect its lifecycle to durable job history; this implementation does not invent a queue or start imports from the web dashboard.
