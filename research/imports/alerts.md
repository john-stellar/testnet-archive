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
mail relay and add an explicit recipient using
`systemctl --user edit testnet-archive-import-alerts.service`:

```ini
[Service]
ExecStart=
ExecStart=%h/.local/share/testnet-archive/.venv/bin/python -u tools/imports/alerts.py --database %S/testnet-archive/import-jobs.sqlite --state %S/testnet-archive/import-alerts.json --recipient administrator@example.org --stall-seconds 3600 --queue-depth-threshold 100 --rate-window-seconds 3600 --minimum-attempts 10 --failure-rate-threshold 0.1 --retry-rate-threshold 0.25
```

Replace the example mailbox with the authorized recipient and verify actual
mail delivery through your relay. No remote mail credentials belong in the
repository. Without a recipient, the journal and unit failure are the alert
channel. Mail contains only job IDs, states, queue-depth counts, thresholds, and
observed stall duration. One message batches newly observed conditions; the private monitor
snapshot suppresses repeat email until the condition clears or the recipient
changes. Failed mail submission is retried on subsequent scans. Delivery is
at-least-once (a crash after relay acceptance but before saving state may
duplicate mail); relay acceptance is not proof of inbox delivery.

Keep the monitor snapshot in persistent private state, separate from the
queue. It is atomically replaced after scans; deleting it resets observations
and deduplication. Old failed jobs are reported on the first scan. Adjust the
stall threshold to the archive's normal processing times. Stop monitoring with
`systemctl --user disable --now testnet-archive-import-alerts.timer`.
The existing Archive integrity Python matrix discovers the offline monitor
tests; no mail relay or live administrator address is needed in CI.
