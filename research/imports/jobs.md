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

    python tools/imports/job-worker.py --database /path/to/jobs.sqlite --archive /path/to/archive

Invoke again to process the next queued job, or enable the persistent worker
service described below. The worker uses the existing
immutable collector and verifies previously retained batches before reuse.
Only one cooperating worker coordinator can own a database at a time. Pause and cancellation
are cooperative: a running object may finish before the worker stops; already
published objects are never deleted by these controls. Resuming a paused job
requeues it, preserving its checkpoint. Each claim has a private random lease
token and a UTC epoch expiration (300 seconds by default; set `--lease-seconds`
between 1 and 86400). Each active parallel job renews its own lease every third of its duration
and at each whole-object checkpoint. A replacement worker recovers only
expired claims: running jobs return to the queue, pausing jobs become paused,
and canceling jobs become canceled. Recovery never advances the checkpoint. Before collecting an object, the worker
persists an in-flight marker alongside the cursor. On retry of that object,
a published backup is checked locally (canonical source, manifest digest,
listed size, and complete decoded batch header) without another upstream
request. Invalid backups fail closed, and an unpublished object is downloaded
normally. Fresh object attempts still recheck existing backups against upstream.
A valid published backup can be reused even if a crash left its collector
reservation; the reservation itself is not removed automatically.
A stale token cannot renew or update a checkpoint, even after another worker
claims the same job. Existing SQLite queues are upgraded on their next write;
stop old workers before upgrading, because legacy active rows lack leases.
Keep the archive-host lock: a coordinator stalled while holding that lock must
first exit or be stopped before another cooperating coordinator can run. A crashed
worker can be restarted after lease expiration; an orphaned collector
reservation still requires the existing manual recovery procedure. Failed and
canceled jobs are terminal; a new selection can be queued.
No worker is started automatically by an HTTP request. Partial upstream coverage
remains partial: only listed objects are queued, not missing ledger ranges.

## Persistent worker service

The same CLI can continuously drain the FIFO queue and wait interruptibly
when there is no eligible job. It does not accept HTTP job submissions;
submission still requires the administrator's existing authorization.

    python tools/imports/job-worker.py --continuous --poll-seconds 5 --database /path/to/jobs.sqlite --archive /path/to/archive

Install the user unit on a persistent Linux host with the repository
and virtual environment in the same locations as the existing systemd
collection units (see [deployment instructions](../../deploy/systemd/README.md)):

    install -m 0644 deploy/systemd/testnet-archive-worker.service ~/.config/systemd/user/
    systemctl --user daemon-reload
    systemctl --user enable --now testnet-archive-worker.service
    journalctl --user -u testnet-archive-worker.service -n 100

The default queue is %S/testnet-archive/import-jobs.sqlite and the
archive is %S/testnet-archive/backups, where %S is the systemd user
state directory (normally ~/.local/state). Set the administrator's
TESTNET_ARCHIVE_IMPORT_JOBS_DATABASE to that exact absolute database
path; use a service override for a different queue or archive.
Both processes need access to the same trusted persistent directory.
The unit uses a private umask; do not expose the queue to public clients.
Use one coordinator per queue and keep the SQLite database and its worker
lock on the same local persistent filesystem. Enable lingering for
unattended operation if required.

The default concurrency is one job. To run up to four jobs concurrently, add
`--workers 4` to the continuous command (or replace ExecStart in a systemd
user service override, then restart the unit). The allowed range is 1–32;
one-shot mode always runs one job. Jobs are claimed in FIFO groups of up to
the configured size, and each job processes its batches in order. The next
group begins once all active jobs finish or stop. Reports are emitted in claim
order. The cap is per queue coordinator, not across different queues.

The worker polls every five seconds when idle. Completed, paused,
canceled, and failed jobs are reported as JSON records in the journal;
failed jobs are not automatically retried. The next eligible job
continues even after a terminal job failure. Infrastructure errors
terminate the process and systemd restarts it after ten seconds.
Monitor unit status, failure records, and queue backlog separately;
a running unit does not establish successful imports.

SIGTERM or SIGINT stops claiming jobs and permits the active object
to finish and checkpoint. The systemd unit uses `KillMode=mixed` so its
initial termination signal reaches the coordinator, not the active collector
subprocess; forced shutdown still applies to the whole service control group. Each still-running job returns to queued;
pause, cancellation, failure, and completion retain their existing
precedence. Restart resumes the saved checkpoint. If the five-minute
systemd stop timeout is exceeded or the host crashes, the next worker
recovers the abandoned running state after its lease expires.
A stale collector reservation may still require manual recovery.

    systemctl --user stop testnet-archive-worker.service
    systemctl --user disable testnet-archive-worker.service

Stopping does not cancel jobs or remove retained data. Each worker
object uses the same archive-root lock as scheduled collection and
full audits; it waits until those operations release the lock. Parallel
workers share the root lock while reserving a stable reset-qualified batch
lock stripe exclusively, preventing duplicate simultaneous processing even
across cooperating queue coordinators using the same local archive. Lock
stripes are retained and unrelated keys may occasionally share a stripe. The
stop timeout also applies while waiting for this lock. Coordinate
manual maintenance with both services. Existing per-object immutable
collector reservations remain in effect.
This service uses the current SQLite queue, not the separate PostgreSQL
job schema; no host is provisioned or service enabled by CI.

## Optional worker health probe

Set `TESTNET_ARCHIVE_WORKER_HEALTH_PORT` to an unused TCP port (1–65535)
for the continuous worker. For example, add this user-service override
with `systemctl --user edit testnet-archive-worker.service`:

    [Service]
    Environment=TESTNET_ARCHIVE_WORKER_HEALTH_PORT=8765

Restart the service, then check its liveness from the same host:

    systemctl --user restart testnet-archive-worker.service
    curl --fail --max-time 3 http://127.0.0.1:8765/healthz

GET returns HTTP 200 and `{"status":"ok"}`; HEAD returns the same status
without a body. The listener binds only to IPv4 loopback, returns no
job or configuration details, and cannot submit work or modify the
queue. Do not proxy it publicly. Leave the variable unset to disable
the listener; use different ports for separate workers. Invalid ports
or occupied sockets prevent continuous worker startup rather than
silently disabling monitoring. One-shot invocations do not listen.

The probe runs independently of collection, including while the worker
is idle, processing an object, or draining during graceful shutdown.
It stops when the worker exits. This is a process liveness check, not
proof of database readiness, recent progress, upstream availability,
or successful imports; monitor queue progress and failures separately.

## Per-job resource ceilings

The worker enforces positive, operator-only limits in both continuous and
one-shot mode. Override the defaults in the worker command or systemd
ExecStart override:

| Flag | Default |
| --- | --- |
| `--job-memory-bytes` | 1 GiB |
| `--job-disk-bytes` | 128 GiB |
| `--job-network-bytes` | 256 GiB |
| `--job-runtime-seconds` | 86400 (24 hours) |

Each collection attempt runs in a fresh POSIX subprocess with a hard
address-space limit (not a shared process-wide RSS limit). The coordinator
and other parallel jobs remain independent. Before reading any valid
HTTP response body, the worker durably charges its declared compressed
length against both network and disk budgets, plus a maximum-size manifest
allowance against disk. This conservatively counts retries and rechecks,
including discarded partial downloads, without charging already-published
objects verified locally on recovery. Reservations are never refunded.
Disk measures logical archive payload/metadata bytes written, not filesystem
allocation, directory entries, queue overhead, or pre-existing archives;
network measures HTTP object payload, not headers, TLS, or transport overhead.
These are not host disk quotas or cloud billing limits. Keep separate
host-level limits and free-space monitoring.

Runtime is elapsed wall time from the first bounded object attempt, including
pauses and recovery downtime, so restarting the coordinator cannot renew
the allowance. The remaining duration bounds the entire child invocation,
including lock acquisition, retries, and validation. On expiry the child
is terminated and, if necessary, killed after a two-second cleanup grace.
A hard kill may leave a reservation requiring the existing recovery procedure.
Budget exhaustion or child failure fails the current job without advancing
its checkpoint; other jobs can continue. Already-published immutable data
is never deleted. Limits are persisted as consumption in the private queue,
and the current operator ceilings apply on resume. Existing queues acquire
zeroed counters on upgrade; earlier resource use is not reconstructed.

## Processing metrics

Each worker claim records its latest measurement in the private SQLite queue,
in `import_job_metrics` (one row per job). The measurement is written in
the same transaction as each whole-object boundary, including failure,
pause, cancellation, and graceful requeue. Read it without modifying the
queue through `JobStore(database).metrics(job_id)`; old jobs without
measurements return None. No public endpoint is added.

Throughput is checkpointed objects per elapsed monotonic second during the
current claim, including lock waits and retries. Estimated remaining seconds
are available only after a positive rate is observed while running, or zero
when completed. This is a projection, not a deadline. Resuming starts a new
measurement at the existing cursor; previous completed objects are not
credited to the new claim. Snapshots describe the last persisted boundary,
not live activity or current queue state after a separate control request.

Resource measurements include received object response payload bytes (including
chunks returned during failed/retried downloads), checkpointed listed
compressed bytes (including reused objects), coordinator job-thread CPU seconds and
filesystem input/output block counts when supported, and coordinator process-wide
peak RSS in bytes on Linux/macOS. The coordinator RSS is shared by parallel
jobs, not attributable to one job. Bounded collector children report their
own CPU seconds, filesystem input/output blocks, peak RSS (maximum across this
claim's children), and received payload bytes when they exit. Child CPU and
block counters are summed separately from the coordinator. A child that exits
without a complete report (for example, a hard kill) makes the claim's payload
and child resource measurements unavailable, rather than falsely reporting
zero. `child_attempts` and `child_reports` indicate report completeness. Block counts are not disk-space usage; payload bytes exclude
HTTP headers, transport overhead, and bytes not returned by a read. No
source URLs, file paths, errors, or lease credentials are recorded.


## Usage measurements

Each worker claim persists one replaceable snapshot in the private
import_job_metrics_history table, keyed by a random claim identifier. The
existing import_job_metrics table remains the latest-per-job snapshot used
by the dashboard. Claim history includes received object-payload bytes,
collector CPU time when every bounded child reports successfully, coordinator
thread CPU time, and the claim's final recorded timestamp. Interrupted claims
retain their last available snapshot when the worker's final persistence step
runs. A hard host or process failure can leave only the last checkpoint.

Received bytes count response-body payload bytes, including retry attempts;
they exclude HTTP headers, TLS, transport overhead, and unrelated host
traffic. A missing measurement remains unknown, not zero. Claims are assigned
to the billing period containing their last recorded checkpoint, so a claim
spanning a period boundary is not split across periods.

Use [network transfer and operating-cost monitoring](../operating-cost-monitoring.md)
to aggregate claim history and compare it with provider-reported transfer and
spend. The report is read-only and does not expose job IDs, object keys,
source URLs, file paths, errors, or lease credentials.
