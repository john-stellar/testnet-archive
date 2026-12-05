# Bulk collection processing progress

The existing resumable bulk collector can publish a private, atomic JSON
snapshot while it runs:

```sh
python tools/bulk-download.py --all --archive /srv/archive \
  --progress-file /srv/private/import-progress.json
```

Set the administrator WSGI service's TESTNET_ARCHIVE_IMPORT_PROGRESS to the same
absolute path. Use a private directory readable by the service and writable by
one collector only; the snapshot is replaced atomically with a private temporary
file. Do not publish it to the public explorer. The dashboard reads without
writing or executing collection; reload to update.

The latest snapshot records a UTC update timestamp, phase, current reset,
listed batches, newly collected batches, verified reusable batches, failed
batches, and resets not yet listed. Remaining listed work includes failures
requiring retry/inspection and unattempted batches. A full-scope progress bar
appears only after all selected resets have been listed; failures never count
as successful completion. A finished pass can still have remaining failures.
The CLI retains its final JSON report on stdout. An orderly CLI interruption
records the last known counters; a crash may leave an old snapshot. This is
not a heartbeat, live byte-transfer meter, database-import progress, or a
claim that the upstream listing includes all historical ledgers. No new mutation route is introduced.

## Queued import jobs

When TESTNET_ARCHIVE_IMPORT_JOBS_DATABASE is configured, the same dashboard
also reads persisted whole-object checkpoints from the job store. It shows
up to 100 jobs, prioritizing running/pausing/canceling jobs, then queued/paused
jobs, then terminal jobs. Each row shows its recorded state, checkpointed
objects out of the resolved total, and remaining objects. Failed or canceled
jobs can have remaining objects but are terminal, not automatically retried.
Reload the dashboard to refresh. The queued-job display does not start a worker,
change job state, or imply worker liveness or database-import completion.
