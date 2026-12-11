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
