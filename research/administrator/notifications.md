# Administrator notifications

Configure one monitored administrator mailbox with the runtime environment
variable `ARCHIVE_ADMIN_NOTIFICATION_EMAIL`. The collection, storage, public
service, and import monitors accept the same destination; each CLI's optional
`--recipient` argument overrides the environment value. An empty or absent
recipient disables email without disabling the JSON report, journal alerts, or
nonzero exit status. No recipient or mail credentials are provisioned by this
repository.

## Local mail relay

The monitor submits mail through the fixed
`/usr/sbin/sendmail -oi -t` interface. Configure a local sendmail-compatible
relay on the persistent host, and keep relay credentials and provider-specific
configuration in the host's protected configuration or credential provider,
not in Git, command arguments, or public CI variables.

Test delivery as the same operating-system account that runs the monitor:

```sh
ARCHIVE_ADMIN_NOTIFICATION_EMAIL=administrator@example.org \
  python tools/admin/notifications.py --test
```

Replace the example address with the authorized, monitored mailbox. Verify
receipt in the destination inbox; successful relay submission alone does not
prove inbox delivery. The test command sends one explicit test message and
does not change alert deduplication state.

For the persistent import-alert systemd unit, configure the service environment
with a drop-in:

```sh
systemctl --user edit testnet-archive-import-alerts.service
```

```ini
[Service]
Environment=ARCHIVE_ADMIN_NOTIFICATION_EMAIL=administrator@example.org
```

Then reload and test the service:

```sh
systemctl --user daemon-reload
systemctl --user start testnet-archive-import-alerts.service
journalctl --user -u testnet-archive-import-alerts.service -n 50
```

The CLI's `--recipient` option remains available for one-off invocations.
For collection, storage, and public-service monitors, export the same
environment variable in the host scheduler that launches the command. See the
[import monitor runbook](../imports/alerts.md),
[storage quota and billing monitor](../storage/quotas.md), and
[public service monitor](../public/service-monitoring.md) for their schedules
and alert conditions.

## Supported alert sources

- `tools/imports/alerts.py` reports failed or stalled jobs, expired leases,
  and excessive queued work. Its required private `--state` snapshot already
  deduplicates active conditions and retries failed mail submission.
- `tools/collection/alerts.py` reports collection failures, local backup
  verification failures, upstream source coverage gaps, and uncollected
  published ranges.
- `tools/storage/alerts.py` reports retained-byte quota and estimated or
  provider-reported monthly cost thresholds. Provider-native billing alerts
  remain a separate required control.
- `tools/public/monitor.py` reports unavailable or slow public endpoints when
  run on a host with the configured local relay.

For another monitor, import `notify_admin` and `resolve_recipient` from
`tools.admin.notifications`, then pass JSON-object alerts to
`notify_admin(component, alerts, recipient=resolve_recipient(args.recipient),
state_path=args.notification_state)`. The complete alert object defines its
identity by default. If a measurement changes on every scan, supply stable
`identity_fields` (for example `("kind", "endpoint")`) so one active
condition does not generate repeat email; the full alert remains in the
message.

The collection, storage, and public-service monitors share a private
notification snapshot. By default it is stored in the systemd-provided
`STATE_DIRECTORY`, `$XDG_STATE_HOME/testnet-archive/`, or
`~/.local/state/testnet-archive/`, in that order. Override the file location
with `ARCHIVE_ADMIN_NOTIFICATION_STATE` or the CLI's
`--notification-state` option where available. Keep its parent directory
private (mode 0700) and the state and lock files private (mode 0600). The
snapshot contains the recipient and hashes of active alert conditions, not
alert payloads.

A message batches newly observed conditions. The same condition is not emailed
again while it remains active; clearing it rearms a future notification, and
changing the recipient sends active conditions to the new destination. A
failed submission does not advance the snapshot, so the next scan retries.
A crash after relay acceptance but before state replacement can produce a
duplicate message (at-least-once delivery). Preserve the state directory across
restarts to retain deduplication.

Alert messages contain bounded monitor summaries, not request bodies, cookies,
credentials, lease tokens, provider exception payloads, or raw administrator
audit rows. The notification facility does not email individual administrator
authentication events. Keep host journal retention and monitoring of failed
units enabled as an independent fallback, including when email is configured.

## GitHub-hosted monitoring

The scheduled Collection alerts and Public service monitoring workflows run on
ephemeral GitHub-hosted runners. They expose failed runs and retained reports
through GitHub Actions; those runners do not have the persistent host's local
sendmail relay. Enable repository Actions notifications for the responsible
operator account in GitHub's repository watch and notification settings, and
verify that the account's email notifications are enabled. Do not assume that
setting a repository variable creates an arbitrary email destination. If a
workflow is moved to a self-hosted runner, configure its relay and private
runtime environment separately.

This repository cannot select an operator's GitHub notification preferences,
configure a provider billing account, or verify an external inbox. Record the
primary and backup recipient, relay owner, last successful test, and escalation
procedure in the private operator runbook.
