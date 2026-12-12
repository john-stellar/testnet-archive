# Recurring collection and integrity audits

Install these user-level systemd units on a persistent Linux host dedicated to the archive. GitHub-hosted CI runners are ephemeral and must not be used as the sole backup store. No cloud credentials are required for the public Galexie source. The operator must provide persistent storage with adequate capacity; this installation does not provision a host or remote backup.

From a trusted checkout of this repository:

```sh
mkdir -p ~/.local/share ~/.config/systemd/user
git clone https://github.com/john-stellar/testnet-archive.git ~/.local/share/testnet-archive
cd ~/.local/share/testnet-archive
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
install -m 0644 deploy/systemd/*.service deploy/systemd/*.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now testnet-archive-collect.timer testnet-archive-audit.timer
systemctl --user start testnet-archive@collect.service
systemctl --user list-timers
```

For unattended operation after logout, enable lingering for the dedicated account using `loginctl enable-linger "$USER"` (administrator permission may be required). Keep the checkout on a reviewed revision and update its dependencies deliberately. The units use the user state directory (normally `~/.local/state/testnet-archive/backups`); put that directory on persistent storage before enabling collection. Do not place backups in the Git checkout or a directory writable by untrusted users.

Collection starts hourly at minute 15 UTC, inventories all currently exposed resets by default, processes approved older resets and lower ledgers first, and collects up to 100 missing batches per invocation. By default it downloads nothing. Before enabling collection, review the listed reset dates and run `systemctl --user edit testnet-archive@collect.service` to set an explicit allowlist, for example:

```ini
[Service]
ExecStart=
ExecStart=%h/.local/share/testnet-archive/.venv/bin/python tools/scheduled-archive.py collect --archive %S/testnet-archive/backups --authorize-reset 2025-01-01
```

Replace the illustrative date with an approved reset. Repeat `--authorize-reset` for each approved date, including previously collected resets that should continue importing. Run `systemctl --user daemon-reload` after editing. Unapproved dates appear in the JSON `awaiting_authorization` list; a new listing or an existing backup never grants permission. Keep the audit service unchanged.

Optionally repeat `--reset YYYY-MM-DD` in the same service override to restrict
inventory to selected dates, including late batches from older resets. Selection
is independent of authorization: only selected, explicitly authorized dates may
be collected. Without `--reset`, all visible dates are inventoried, but downloads
still require `--authorize-reset`. The batch limit applies across the selection.
Changing the selection never deletes backups; the full audit still covers the
entire archive. An empty upstream listing does not prove the end of a reset.

Existing approved backup paths are skipped without replacing their contents. Deferred batches are reconsidered next run. An interrupted or failed run leaves already published backups intact; investigate failures and stale per-batch reservations using the repository's recovery guidance. Adjust limits or paths using a user service override if required. The daily audit begins at 03:45 UTC, verifies stored bytes, decoded sequences, and header hash chains, and fails on corruption, overlapping/mismatched links, or an empty archive. Gaps remain unverified and are not proof of corruption. These checks do not establish consensus authenticity or independently pinned digests.

Both modes share an OS lock, so an audit cannot read while the scheduled collector publishes. Each service has a 12-hour timeout. Persistent timers trigger once after missed calendar events rather than replaying every missed hour. The timers do not provide a hard guarantee against data disappearing upstream before collection; monitor backlog, runtime, storage capacity, and failures. Do not run unsynchronized manual writes against the same archive.

```sh
journalctl --user -u testnet-archive@collect.service -n 100
journalctl --user -u testnet-archive@audit.service -n 100
systemctl --user start testnet-archive@audit.service
systemctl --user status testnet-archive@audit.service
```

Reports are written to the service journal. Configure journal retention and external alerting for failed units on the host; failures are intentionally not suppressed. To stop future scheduled runs, disable both timers with `systemctl --user disable --now testnet-archive-collect.timer testnet-archive-audit.timer`. This does not delete any backups.

## Listing-only source inventory refresh

The independent inventory service scans every public reset and batch listing page,
without downloading XDR or changing the imported archive or backup store. Enable
it separately after installing the units above:

```sh
systemctl --user daemon-reload
systemctl --user enable --now testnet-archive-inventory.timer
systemctl --user start testnet-archive-inventory.service
journalctl --user -u testnet-archive-inventory.service -n 100
```

The timer runs hourly at minute 37 UTC, including one catch-up after missed
events. The service writes the complete latest successful snapshot to
`~/.local/state/testnet-archive/source-inventory.json` (or the configured
systemd user state directory). The snapshot retains all reset-qualified source
object keys, listed sizes, ledger ranges, and coverage summaries, with UTC scan
start and completion times. An OS lock serializes refreshes; a failed scan or
publication does not replace the previous successful JSON. The service has a
one-hour timeout. Monitor failed units and the snapshot's `observed_at` age; the
schedule is not proof that a fresh scan succeeded. The snapshot is a current
listing observation, not a historical observation database or imported ledger
catalog. Use the separate persistent discovery catalogs to retain first/last
observations across scans.

For operators without a persistent host, the Source inventory refresh GitHub
Actions workflow runs daily at 04:37 UTC and can be dispatched manually. It
uploads a complete timestamped JSON artifact only on success, retained for
30 days; hosted runners do not maintain a persistent database. Download the
latest successful artifact rather than interpreting a failed run as missing
history. The workflow does not commit generated inventories or require secrets.

Disable the independent timer with
`systemctl --user disable --now testnet-archive-inventory.timer`. The last
successful snapshot is retained.

## Independent object-storage integrity audit

The separate read-only object audit streams every reset-qualified artifact and
backreference manifest in an independently pinned catalog through the configured
S3 adapter. It compares SHA-256 and byte counts, not ETags, and fails on missing,
unexpected, duplicate, truncated, or changed objects and incomplete listings.
Use a dedicated namespace containing only the pinned archive objects. A
concurrent publication may cause an audit failure; coordinate publication and
catalog updates, and retry with the corresponding independently trusted catalog.
This is not a point-in-time snapshot or a proof of consensus authenticity.

Configure an explicitly selected storage environment using the existing storage
environment documentation and a read-only SDK identity. In
`~/.config/testnet-archive/object-audit.conf`, set the non-secret storage
environment and bucket configuration, plus `ARCHIVE_AUDIT_PINS` (absolute path
to the independently retained catalog) and `ARCHIVE_AUDIT_PINS_SHA256`
(the independently retained exact SHA-256). Keep credentials in the SDK's
credential chain, not this file. Protect the catalog and configuration outside
the audited namespace.

After installing the units as above:

```sh
systemctl --user daemon-reload
systemctl --user enable --now testnet-archive-object-audit.timer
systemctl --user start testnet-archive-object-audit.service
journalctl --user -u testnet-archive-object-audit.service -n 100
```

The persistent timer runs daily at 05:45 UTC, separately from the local ledger
audit. The full scan reads all pinned bytes and may incur request and egress
costs. Monitor failed runs, report age, runtime, and journal retention.
No objects are repaired or removed. To stop future runs, disable the timer
with `systemctl --user disable --now testnet-archive-object-audit.timer`.
For offline verification, use the same CLI with `--local-root`.

## Object-storage growth and quota monitoring

The storage-alerts service runs the existing read-only capacity and billing
assessment hourly, records retained-byte history, and forecasts when the
configured quota may be reached. It only lists the selected object namespace;
it does not read or modify archive objects. Run it on the persistent archive
host, not as the only monitor on an ephemeral CI runner.

Create a non-secret configuration file. Set exactly one of the bucket or local
root settings; the bucket example uses the production environment naming
convention:

```sh
mkdir -p ~/.config/testnet-archive
chmod 0700 ~/.config/testnet-archive
cat > ~/.config/testnet-archive/storage-alerts.conf <<'EOF'
TESTNET_ARCHIVE_STORAGE_ALERTS_BUCKET=example-archive-production
TESTNET_ARCHIVE_STORAGE_ALERTS_PREFIX=production/
TESTNET_ARCHIVE_STORAGE_ALERTS_REGION=us-east-1
TESTNET_ARCHIVE_STORAGE_ALERTS_MAX_BYTES=1000000000000
TESTNET_ARCHIVE_STORAGE_ALERTS_MONTHLY_BUDGET_USD=10.00
TESTNET_ARCHIVE_STORAGE_ALERTS_MONTHLY_USD_PER_GB=0.00695
TESTNET_ARCHIVE_STORAGE_ALERTS_WARNING_PERCENT=80
TESTNET_ARCHIVE_STORAGE_ALERTS_GROWTH_WINDOW_HOURS=24
TESTNET_ARCHIVE_STORAGE_ALERTS_GROWTH_WARNING_DAYS=30
TESTNET_ARCHIVE_STORAGE_ALERTS_GROWTH_CRITICAL_DAYS=7
EOF
chmod 0600 ~/.config/testnet-archive/storage-alerts.conf
```

Supply `TESTNET_ARCHIVE_STORAGE_ALERTS_ENDPOINT_URL` only when using a custom
S3-compatible endpoint. For local storage, replace the bucket setting with
`TESTNET_ARCHIVE_STORAGE_ALERTS_LOCAL_ROOT=/path/to/archive` and remove the
prefix and endpoint settings. Keep the growth state outside that local root.
The byte quota, monthly budget, and monthly per-GB rate are required; choose
them from the approved capacity and provider pricing runbook. An optional
`TESTNET_ARCHIVE_STORAGE_ALERTS_MONTH_TO_DATE_USD` value is operator-supplied
billing data, not a billing API integration.

The configuration file contains no credentials. Use the standard SDK
credential chain and a read-only identity with permission to list only the
selected bucket and prefix. Protect the file and directory as shown above.

After installing the units as described earlier:

```sh
systemctl --user daemon-reload
systemctl --user enable --now testnet-archive-storage-alerts.timer
systemctl --user start testnet-archive-storage-alerts.service
journalctl --user -u testnet-archive-storage-alerts.service -n 100
systemctl --user status testnet-archive-storage-alerts.timer
```

The persistent timer runs hourly. Its state file is stored at
`%S/testnet-archive/storage-growth.json`, outside the object namespace, with
directory mode `0700` and file mode `0600`. It retains at most one sample per
hour for 90 days. The first run establishes a baseline; the default 24-hour
growth forecast becomes available after a full window. Warnings default to
30 days projected time to quota and critical alerts to 7 days. Configure the
horizons to match the recovery lead time and storage procurement process.

The JSON report and alert details are written to the service journal. Exit
status 1 means a quota, cost, or growth threshold was reached; status 2 means
the listing, state, or configuration check failed. Configure external host
alerting for failed/nonzero units and monitor journal retention; the unit does
not send email or configure provider billing notifications.

Disable future checks with:

```sh
systemctl --user disable --now testnet-archive-storage-alerts.timer
```

## Automated PostgreSQL backups

The separate persistent database-backup timer creates private daily logical
snapshots, independent of raw Galexie collection. See the [database backup
runbook](../../research/database/backups.md) for configuration, verification,
offsite preservation, and recovery. Enable this timer only after configuring
an authorized backup identity and durable private storage.

## Deploy the persistent ingestion worker

On the dedicated Linux archive account, first complete the checkout, virtual
environment, persistent storage, and lingering setup above. Configure the
administrator API to use the same local queue and archive paths as the worker
(see [queue and worker operations](../../research/imports/jobs.md)). Do not
start a second coordinator against the same queue.

From the reviewed checkout at `~/.local/share/testnet-archive`, run:

```sh
python3 deploy/systemd/deploy-worker.py
systemctl --user status testnet-archive-worker.service
journalctl --user -u testnet-archive-worker.service -n 100
```

The deployment command checks lingering, the user manager, and the worker CLI
before installing the unit. It preserves drop-ins and refuses to replace a
different installed unit; reconcile any custom unit manually before retrying.
It reloads systemd, enables the unit for unattended startup, restarts it at
its existing checkpoint boundary, and checks enabled and active status.
The command returns nonzero on failure; enablement or installation may already
have occurred, so inspect the journal and unit state before retrying.

Active status alone is not proof of successful ingestion. Inspect the durable
worker registry using the actual queue database path:

```sh
.venv/bin/python tools/worker/registry.py --database "${XDG_STATE_HOME:-$HOME/.local/state}/testnet-archive/import-jobs.sqlite"
```

Confirm a new online registration after activation and that its heartbeat
advances. Verify queue progress on an authorized import, if available. Record
the reviewed revision, host/environment, and verification time in the
operator's deployment record. For a rollback, stop the service, restore the
previous reviewed checkout and compatible dependencies, then run the
deployment command again; do not roll back queue state or overwrite retained
archive objects. CI exercises the deployment procedure offline without starting
a production worker. This repository does not provision a persistent host.

### Worker deployment acceptance and routine maintenance

Use the systemd service above or the [reproducible worker container](../worker/README.md)
as alternative supervisors, not as concurrent coordinators for the same queue.
For a container, pin the reviewed image digest, mount durable private state at
`/state`, and grant UID/GID 10001 the necessary access. Configure the container
supervisor to allow graceful termination before forced shutdown. Keep the
administrator's queue path aligned with the same persisted database, and
preserve the archive-root and queue locking semantics. The image smoke test
uses disposable state; it is not a production installation.

Before commissioning either supervisor:

- Confirm the dedicated service identity, [environment isolation](../environments.md),
  reviewed revision, dependency profile, durable filesystem capacity, and
  correct absolute queue and archive paths. Keep credentials outside the
  checkout and image; do not copy production state to staging.
- Rehearse activation, graceful stop, and restart with disposable approved
  fixtures. Confirm the worker registers, advances a checkpoint, and resumes
  without replacing retained objects. The current worker uses SQLite;
  applying PostgreSQL migrations does not move its queue.
- Record the effective worker concurrency and resource ceilings, using the
  [job controls and limits](../../research/imports/jobs.md). Start with one
  job unless capacity measurements justify more. Verify alert delivery and
  independent preservation copies before accepting unattended operation.

#### Interrupt and resume an authorized production import

Rehearse the procedure in staging first. Schedule an approved maintenance
window on the persistent archive host. Use a small, explicitly authorized
multi-object job with sufficient remaining runtime, disk, and network
budgets. Stop new submissions and coordinate other archive writers; do not
interrupt unrelated jobs. Confirm the effective supervisor configuration
allows the coordinator to drain the current object before killing children
(systemd `KillMode=mixed` and the configured stop timeout). Preserve reviewed
local overrides when upgrading the unit.

1. Through the authenticated administrator interface, record the job ID,
   selected reset-qualified object keys, total objects, and current
   checkpoint. Wait for the job to be running with work remaining. Record
   hashes of any already published artifacts and manifests, the worker
   registration, and the UTC observation time. Keep the acceptance evidence
   private; do not record authentication headers or lease tokens.
2. Stop the actual supervisor, not an individual collector child:

   ```sh
   systemctl --user stop testnet-archive-worker.service
   systemctl --user is-active testnet-archive-worker.service
   ```

   Require an inactive service and inspect the same job. Normal shutdown may
   complete the active object and should leave unfinished work queued at the
   durable checkpoint, with no decrease in the cursor or replacement of
   retained bytes. If the job completed before the stop, select another
   approved multi-object job; a completed job is not an interruption test.
3. Restart using the same reviewed revision, queue, archive, and budget
   configuration:

   ```sh
   systemctl --user start testnet-archive-worker.service
   systemctl --user status testnet-archive-worker.service
   ```

   Verify a fresh worker registration and advancing heartbeat. Observe the
   original job ID (do not submit a replacement job), check its checkpoint
   advances beyond the stopped position, and require completed state with
   `next_object == total_objects`. Check that previously retained artifact
   and manifest hashes are unchanged and audit all selected objects with
   the existing archive verification procedure. Compare the job's durable
   resource counters and claim history before and after restart; restarting
   must not renew the original resource allowance.
4. Record the stopped and final cursor, state, both worker registrations,
   audit results, retained hashes, and start/stop/restart times. Restore
   normal submissions and scheduled writers only when the acceptance
   checks pass. If the job fails, the stop times out, or an unexpected
   reservation remains, preserve evidence and follow the existing recovery
   procedure below instead of deleting a reservation or resetting a cursor.

The Archive integrity Python matrix rehearses this path using actual worker
and bounded collector subprocesses, a deterministic offline upstream fixture,
and a real termination signal to the coordinator. This demonstrates queue,
budget, and immutable archive behavior in disposable state, not a live
production interruption. Record the actual production exercise separately.

#### Monitor during operation

Enable the [independent import alerts](../../research/imports/alerts.md)
after the queue has been initialized:

```sh
systemctl --user enable --now testnet-archive-import-alerts.timer
systemctl --user start testnet-archive-import-alerts.service
systemctl --user list-timers
journalctl --user -u testnet-archive-import-alerts.service -n 100
```

Review worker and monitor status at each maintenance visit, and configure
external alerting for failures between visits. Check the latest
[durable heartbeat](../../research/worker-heartbeats.md), queue depth, failed
jobs, lease expiry, checkpoint age, and throughput. An idle queue can be
healthy without advancing a cursor; a running process or HTTP liveness
response alone cannot establish progress. Keep enough journal history for
incident investigation, review free disk space and storage growth, and
verify independent backups against the [recovery objectives](../../research/backup-recovery.md).

#### Upgrade or service the host

1. Follow the [coordinated release gates](../README.md#release-ordering).
   Arrange a maintenance window, stop new job submissions through the
   administrator service, and stop the worker. Use the actual configured
   supervisor and state paths; the commands below assume the default systemd
   deployment.
2. Disable relevant scheduled writer timers and wait for any active
   collection or other writers sharing the state to finish or stop before
   taking an offline backup or performing filesystem maintenance. Disabling
   a timer alone does not stop an already running service. Coordinate
   manual writers and other hosts as well.
3. Verify the worker has stopped. Normal shutdown finishes the active object
   and requeues unfinished work at its saved checkpoint. Preserve the
   quiescent queue database and associated SQLite sidecars, archive, and
   reviewed service configuration. Do not copy a live SQLite database as a
   standalone file. Record and verify the recovery copy before changing
   software.
4. Install the reviewed revision and compatible dependencies, review unit
   changes against installed customizations, and apply any required hosted
   database migrations in the prescribed release order. Run the deployment
   helper above (or replace the stopped container with the reviewed image
   while retaining the same state mount).
5. Verify a fresh registration, advancing heartbeat, and representative
   authorized job progress. Restore the previously enabled timers and
   administrator submissions only after the relevant release checks pass.
   Record the revision, verification results, and any unresolved alerts.

```sh
systemctl --user stop testnet-archive-worker.service
systemctl --user is-active testnet-archive-worker.service
```

Expect an inactive service after a successful stop. A failed stop or timeout
requires investigation before changing state. The default unit allows five
minutes to stop, then the supervisor may terminate remaining processes.

#### Recover from interrupted or failed work

After a crash, inspect the journal, registry, job state, and saved cursor.
Confirm the original coordinator has exited before restarting; stale
heartbeats do not prove that a process is dead. An expired claim is recovered
by the worker without advancing the cursor. A replacement may have to wait
for lease expiration. Do not manually clear locks, alter lease tokens,
advance checkpoints, or remove published objects to make a retry succeed.

Use the [abandoned staging recovery procedure](../../research/abandoned-staging-recovery.md)
for orphaned collector reservations: stop all relevant writers, review the
dry run, and preserve recovery evidence. Failed or canceled jobs are terminal;
after diagnosing the failure, submit a new authorized selection if needed.
Pause and resume preserve checkpoints; cancellation is not a maintenance
shutdown. For corruption or lost state, isolate the affected data and use the
verified recovery runbook rather than overwriting retained objects.

Rollback software only when compatible with the current queue and database
schemas. Do not restore an older queue over newly committed work as a routine
rollback. The existing worker deployment, termination, registry, health,
and service tests exercise these repository-side behaviors; actual host
provisioning, backup verification, and maintenance acceptance remain operator
responsibilities.
