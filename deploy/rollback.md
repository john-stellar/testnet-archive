# Application rollback runbook

Rollback restores a previously verified application release, not an earlier
archive. An authorized operator owns each production change. Do not trigger a
rollback automatically on a single failed probe, or change production from CI.

## Prepare before each release

Record the environment, component, currently serving full Git commit SHA,
immutable deployment ID or container image digest, dependency profile, reviewed
configuration revision (without secret values), applied migration history,
queue checkpoint, and timestamp. Retain the previous verified release and
its dependencies separately from the new one. Record successful smoke tests
and an operator-approved rollback target for each independently deployed
component. Keep configuration overrides and persistent data outside releases.
Confirm [database backups](../research/database/backups.md) and
[archive recovery](../research/backup-recovery.md) are ready.

## Contain and assess

1. Declare an incident if a release causes reproducible health, latency,
   authorization, integrity, or queue-progress regressions. Record the failed
   release, symptoms, affected components, logs, and last known good release.
   Pause further promotions and disable automatic migration dispatches if
   appropriate; an already running migration must finish or be investigated.
2. Keep unaffected read-only services serving only verified records. Stop
   affected writers and publishers at their existing checkpoint boundaries;
   coordinate timers, import submissions, and the worker so no second
   coordinator runs against the same queue. Preserve journal and audit
   evidence, committed batches, queue progress, and public release identities.
3. From a trusted checkout containing both releases and their ancestry, run
   the read-only gate using the full SHAs from the deployment record:

   ```sh
   python3 deploy/rollback-preflight.py "$CURRENT_SHA" "$TARGET_SHA"
   ```

   A nonzero result blocks the ordinary application rollback path. Missing
   history requires fetching the reviewed commits, not substituting a branch
   tip. Migration differences require explicit database compatibility review.
   Even a successful gate compares only version-controlled migration files and
   runner; it cannot verify the live schema, applied history, SQLite queue
   format, derived representation, configuration, or retained data.
4. Compare actual applied PostgreSQL migration names and checksums against the
   target's expectations, and verify SQLite schemas, derived representation
   versions, configuration, and inter-service API compatibility on a separate
   representative environment. If incompatible or uncertain, keep affected
   writers stopped and choose a reviewed forward fix. Follow
   [migration procedures](../research/database/migrations.md); never delete
   migration history or run reverse SQL as part of application rollback.
   Data loss or corruption requires separate
   [database restoration](../research/database/restoration.md) and archive
   recovery authorization, not restoration over live state.

## Restore the affected application

- **Static explorer and download gateway (Vercel):** in the correct production
  project, select the recorded, previously verified deployment in the
  Deployments dashboard and use the production rollback action. Verify the
  deployment ID, production domains, current compatible runtime configuration,
  and approved download origin. Do not promote a preview solely because it
  has the same branch name. Keep the failed deployment for investigation.
- **Public and administrator APIs:** stage the exact reviewed target revision
  with its recorded dependencies, keeping current compatible configuration and
  read-only/public versus administrative identities separate. Run the
  applicable [environment preflight](environment.md) in the target release.
  Start the candidate on the existing private service boundary, verify its
  health and readiness, then switch ingress using the host's service manager.
  Do not route the public API to administrative endpoints or start writes
  until compatibility is confirmed.
- **Persistent worker and schedules:** stop the affected worker using
  `systemctl --user stop testnet-archive-worker.service` on the dedicated
  account. Stop affected timers and wait for any active jobs to finish or
  terminate safely. Restore the exact reviewed source and matching dependency
  environment at the configured checkout path without replacing persistent
  queue or archive directories. Reconcile changed unit files deliberately,
  preserving custom drop-ins. Use the
  [worker activation procedure](systemd/README.md), including its registry
  heartbeat check. If using the [container](worker/README.md), replace the
  stopped container with the previously verified immutable image digest,
  retaining its existing persistent volume and runtime configuration. Never
  start both versions against the same queue.
- **Public release origin:** restore the reviewed configuration only, validate
  with the existing [Nginx procedure](public-origin/README.md), and reload
  the service using its host manager. Preserve published objects, independent
  pins, and approved release paths. Do not republish older snapshots or
  overwrite released bytes to hide a regression.

For a multi-component incident, stage compatible versions before switching
traffic; restore readers first when safe and resume writers only after
compatibility and verification. Never reset, force-push, or rewrite main
to roll back production. A reviewed Git revert or forward fix may follow.

## Verify and close

Run the [public monitoring procedure](../research/public/service-monitoring.md)
against the actual production origins. Check the explorer and API discovery,
readiness, known reset-qualified records, and unavailable-record behavior.
Verify anonymous requests cannot access administrative routes. Check a known
published artifact's HEAD, range response, and digest against the independent
pin. Verify affected worker registration, advancing heartbeat, preserved
checkpoint, and authorized queue progress; resume only the previously enabled
timers and services. Compare coverage and committed records against the
pre-incident baseline without treating new history as a regression.

If any verification fails, keep affected writers stopped, withdraw the
unhealthy candidate from traffic, and escalate for a reviewed forward fix or
separate recovery. Record the actual serving release IDs, checks, timestamps,
remaining disabled services, incident owner, and follow-up before declaring
recovery. Rehearse the procedure in a nonproduction environment with synthetic
data before enabling it in production. Offline CI tests the Git gate using
disposable repositories; it does not execute a production rollback.
