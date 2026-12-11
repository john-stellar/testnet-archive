# Administrator import alerts

The independent import monitor reads the same persistent SQLite queue as the
worker, in read-only mode. It counts jobs in the `queued` state and emits an
`import-queue-depth` alert when that count exceeds 100 by default. Set
`--queue-depth-threshold N` to choose another positive threshold; exactly N
queued jobs does not alert. Queue depth counts waiting jobs, not their remaining
objects or bytes. Paused, running, pausing, canceling, canceled, and completed
jobs do not inflate the waiting count.

The monitor also detects terminal failed jobs, expired or missing active
leases, and active or queued jobs with no whole-object cursor progress for an
hour by default. It does not mistake a renewed lease for progress. A legitimate
burst can exceed the configured queue threshold; investigate before
intervening. The JSON report always includes the observed `queue_depth` and
`queue_depth_threshold`, including when no alert is active. The monitor never
controls jobs, modifies the queue, or reads object payloads or lease tokens.
The first scan starts the progress observation window; it cannot reconstruct
stalls that ended between scans.

The worker records one durable row for each whole-object attempt in the private
SQLite queue. A retry is an attempt to resume an object whose earlier attempt
did not commit its whole-object checkpoint. Lease recovery marks the abandoned
attempt as interrupted before the next attempt starts. The monitor reports
attempts started during a rolling window (one hour by default), counts both
explicit failures and interrupted attempts in the failure rate, and counts
retry-marked attempts in the retry rate. Both rates use all starts in the window
as their denominator; the report separately exposes in-progress attempts.
Old queues without the attempt table remain readable and report zero attempts
until a worker writes its first new attempt.

Rate alerts require at least 10 attempts in the window by default. The monitor
alerts when the failure rate reaches 10% or the retry rate reaches 25%. Tune
these settings with `--rate-window-seconds`, `--minimum-attempts`,
`--failure-rate-threshold`, and `--retry-rate-threshold`; thresholds are
fractions from greater than zero through 1. Attempt history is retained in the
private queue and contains only job IDs, object ordinals, timestamps, retry
flags, and outcomes, not object keys, payloads, or worker lease tokens.

## Worker heartbeat monitoring

When the worker has created its `import_workers` table, the monitor reports the
100 most recent registrations and derives their status from the persisted
heartbeat interval and timestamp. A registration is online until three
heartbeat intervals have elapsed, stale after that, and stopped when the
worker recorded an orderly shutdown. The newest registration that has not
recorded a stop determines the current worker status, so an older crashed
process does not override a newer live worker, and a newer stopped one does not
hide an older live worker. A stale current registration emits
`import-worker-heartbeat-stale`;
repeated notifications are suppressed until the condition clears. A missing
registry table or an empty registry is reported as `unknown`, not as a healthy
worker. If queued or active work exists while the registry is unknown or the
latest worker has stopped, the monitor emits `import-worker-heartbeat-missing`.
Start the worker once to create its registry; a healthy registration clears
that alert.

## Processing throughput

For active jobs, the report reads the latest persisted `import_job_metrics`
snapshot and publishes each fresh claim's `objects_per_second`, estimated
remaining seconds, completed and remaining object counts, and measurement age.
It sums only fresh, valid rates into `aggregate_objects_per_second`; stale or
unavailable measurements are excluded and counted separately. Freshness uses
the configured `--stall-seconds` window. The measurements are claim-scoped:
resuming a job starts a new rate sample at its saved cursor, and the rate is a
projection rather than a deadline. A job without a completed checkpoint yet
has no measured rate.

Set `--minimum-throughput N` to alert when a fresh active-job rate falls below
N completed objects per second after at least one checkpoint. The default is
`0`, which disables the low-rate threshold while continuing to report
throughput; choose a threshold appropriate to the expected batch sizes and
source latency. The existing no-progress alert still detects jobs that stop
advancing their whole-object cursor, independently of lease renewal or the
minimum-throughput setting.

The monitor never controls jobs, modifies the queue, or reads object payloads,
source URLs, lease tokens, or credentials. The private JSON report includes
only bounded worker and per-job measurements. Email contains alert summaries,
not the full metrics report.

Install the units as described in [the systemd runbook](../../deploy/systemd/README.md).
After initializing the worker queue, enable the independent timer:

```sh
systemctl --user daemon-reload
systemctl --user enable --now testnet-archive-import-alerts.timer
systemctl --user start testnet-archive-import-alerts.service
journalctl --user -u testnet-archive-import-alerts.service
```

The timer runs every five minutes, including a catch-up after missed runs.
The service emits a JSON report and individual journal alerts, exiting 1
when any alert is present and 2 when assessment or delivery fails. Configure
host monitoring of failed units even if email is enabled.

For direct administrator email, configure a working local sendmail-compatible
mail relay and set the shared recipient in a systemd service drop-in using
`systemctl --user edit testnet-archive-import-alerts.service`:

```ini
[Service]
Environment=ARCHIVE_ADMIN_NOTIFICATION_EMAIL=administrator@example.org
```

Replace the example mailbox with the authorized recipient, then run
`systemctl --user daemon-reload`. Verify actual delivery through the relay
and inbox using the
[administrator notification test](../administrator/notifications.md).
The monitor also accepts `--recipient` as a per-invocation override. No remote
mail credentials belong in the repository. Without a recipient, the journal
and unit failure are the alert channel. Mail contains only job IDs, states,
queue-depth counts, thresholds, and observed stall duration. One message
batches newly observed conditions; the private monitor snapshot suppresses
repeat email until the condition clears or the recipient changes. Failed mail
submission is retried on subsequent scans. Delivery is at-least-once (a crash
after relay acceptance but before saving state may duplicate mail); relay
acceptance is not proof of inbox delivery.

Keep the monitor snapshot in persistent private state, separate from the
queue. It is atomically replaced after scans; deleting it resets observations
and deduplication. Old failed jobs are reported on the first scan. Adjust the
stall threshold to the archive's normal processing times. Stop monitoring with
`systemctl --user disable --now testnet-archive-import-alerts.timer`.
The existing Archive integrity Python matrix discovers the offline monitor
tests; no mail relay or live administrator address is needed in CI.
