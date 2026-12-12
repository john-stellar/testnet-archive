# Operational incident and recovery runbook

This procedure coordinates the existing component runbooks. It does not
provision monitoring, authorize production changes, or assert that any
production recovery objective has been demonstrated.

## Declare and assign ownership

Declare an incident on credible evidence of lost or corrupt archive bytes,
incorrect historical identities, unauthorized access, a sustained service
failure, stalled collection, or a failed/missing backup or verification run.
An alert is evidence to investigate, not proof of its underlying cause.
Assign a service owner as incident coordinator, a reliability operator to
maintain the incident timeline and communications, and the affected component
operator to execute recovery. See [operational roles](README.md#infrastructure-costs-and-operational-responsibilities).
Use the private operator contact roster; do not put contact details in Git.
If one person holds multiple roles, record that fact and obtain independent
review of data-integrity and production cutover decisions where possible.

Classify by observed impact:

| Priority | Trigger | Initial action |
| --- | --- | --- |
| Critical | Suspected compromise, integrity loss, incorrect published identities, or loss of primary hosting | Escalate immediately, isolate affected services and writers, preserve evidence, and appoint a recovery owner. |
| High | Public service outage, unavailable backup, stalled import, or loss of redundancy without known data loss | Notify the component and service owners promptly; halt affected changes and establish recovery scope. |
| Advisory | Isolated slow probe, capacity warning, or transient upstream error without confirmed loss | Investigate and track; escalate if sustained, worsening, or unresolved. |

Reassess priority as facts change. Record the first observation, declaration
time in UTC, affected environment, symptoms, known impact, responsible
operators, and next review time. Agree on an update cadence with the service
owner; critical incidents require immediate escalation rather than waiting
for the next scheduled update.

## Contain and preserve evidence

1. Confirm the affected environment, revision, deployment, and time window
   using independent observations. Check monitoring freshness as well as
   results. An unconfigured or missing observation is unknown, not healthy.
2. Pause affected releases, new import submissions, collection schedules,
   workers, and publication as appropriate. Drain or checkpoint writers
   where safe; isolate immediately if continued activity risks corruption.
   Confirm no competing writer or recovery controller remains active.
   Keep unaffected verified read-only services available when safe.
3. Preserve restricted copies of relevant logs, alert reports, audit
   records, queue state and cursors, migration history, retained manifests,
   independent digest pins, public release identifiers, and deployment
   revisions. Record acquisition times and digests. Do not overwrite
   evidence, reset queues, regenerate expected hashes, or delete replicas.
   Keep sensitive evidence private and omit credentials, tokens, and
   private endpoints from incident communications.
4. For suspected credential exposure, isolate affected access, have the
   authorized identity owner revoke and replace affected credentials,
   preserve audit evidence, and verify least-privilege grants before
   reconnecting services. Do not copy suspect runtime configuration.
5. Publish only sanitized, observed service status using the
   [public monitoring procedure](../research/public/service-monitoring.md)
   and the [status schema](../README.md#browser-interface). Service
   availability is separate from historical coverage or verification.
   Do not replace missing history with zero counts or claim that an
   unavailable record never existed.

## Select the recovery procedure

| Incident | Owner and procedure |
| --- | --- |
| Application regression or public outage | Service operator: [rollback](rollback.md), [public monitoring](../research/public/service-monitoring.md), and [production smoke checks](../research/public/deployment-smoke.md). |
| Failed or stalled import, worker loss, or abandoned staging | Import operator: [import alerts](../research/imports/alerts.md), [worker activation](systemd/README.md), and [abandoned staging recovery](../research/abandoned-staging-recovery.md). Reconcile the durable checkpoint before resuming an authorized job. |
| Archive loss, corruption, or conflicting bytes | Archive custodian: [archive recovery](../research/backup-recovery.md), [verification alerts](../research/verification-alerts.md), and [conflict resolution](../research/administrator/conflict-resolution.md). Quarantine disputed data and verify against independent pins. |
| Database failure or disk exhaustion | Database operator: [disk monitoring](../research/database/disk-monitoring.md), [database backups](../research/database/backups.md), and [isolated restoration](../research/database/restoration.md). Reconcile the restored indexes with retained objects. |
| Storage capacity, cost, or missing preservation copy | Archive custodian and billing owner: [storage quotas](../research/storage/quotas.md), [backup retention](../research/backup-retention.md), and [archive recovery](../research/backup-recovery.md). Pause discretionary imports rather than discard verified history. |
| Loss of hosting or deployment configuration | Service owner coordinates [infrastructure recovery](infrastructure-backup.md), archive and database restoration, and the [coordinated release procedure](README.md#release-ordering). |

A component recovery is not a substitute for the others: a PostgreSQL dump
does not include retained object bytes, independent pins, or the separate
SQLite job queue. A deployment rollback does not restore archive data.

## Recover in isolation

Record the chosen recovery point, trusted backup identifiers and independent
digests, expected data coverage, known gaps, authorized recovery operators,
and proposed recovery time and data-loss targets. Use approved targets from
the private operator plan; if absent, record them as unknown and use measured
restore results rather than promise a deadline. The archive runbook's initial
targets are proposals, not guarantees.

For primary-host loss, start from independently retained configuration,
archive copies, pins, database dumps, and private control-state backups.
Provision replacement resources with separate runtime identities and
fresh authorized credentials. Restore into empty isolated targets in a
surviving failure domain. Reconstruct missing derived indexes only from
verified original artifacts and reconcile against previous published
reset-qualified identities and hashes. Record any missing or unpinned
history explicitly. Restore the queue and audit state separately; reconcile
committed work before enabling any imports. Never infer an accepted job
or successful publication from an incomplete checkpoint.

Stage compatible readers and writers against the candidate, with publication
and new jobs disabled. Validate the actual target, not merely a successful
restore command. If a check fails, quarantine the candidate, retain reports,
and escalate or select another independently verified recovery point.

## Recovery acceptance and cutover

The service owner records approval of the candidate and the component
operators' evidence before any production switch. Require the applicable
checks below; record a reason for any genuinely inapplicable check.

- Verify archive artifacts and manifests against independently retained
  pins, and audit decoded sequence coverage. Compare reset-qualified
  ledger identities, hashes, and previously published references. Byte
  and sequence verification alone do not establish consensus authenticity.
- Compare migration checksums, row counts, representative raw records,
  database grants, and restored references to retained objects. Confirm
  queue checkpoints and audit records have been reconciled.
- Check public readiness, anonymous access boundaries, representative
  permanent URLs, and published artifact HEAD, range, and digest checks.
  Confirm unavailable-record behavior and distinguish gaps from empty data.
- Check worker heartbeat and bounded authorized job progress; verify
  monitor, backup, and alert delivery from the actual recovery environment.
- Confirm the recovery point, unresolved gaps, and residual risks are
  accepted. Preserve the previous known-good release and failed candidates
  until the responsible owners approve disposition.

Restore compatible read-only service first when safe. Switch traffic only
after the candidate passes its gates; resume affected writers and timers
in a controlled order after verifying exclusive ownership and checkpoint
compatibility. If verification fails after cutover, withdraw the affected
candidate, stop affected writers, and return to containment. Never overwrite
published objects or change permanent identities to make a check pass.
Reestablish independent preservation copies and verify readback before
declaring redundancy restored.

## Close and learn

Keep a private incident record containing the UTC timeline, impact and
affected reset/range identifiers, severity changes, decisions and approvals,
evidence references, backup/release identities, verification results,
actual recovery duration, data loss or unknown coverage, public status
updates, and remaining risks. Do not include secret values.

Close only after the service owner accepts recovery evidence, monitors show
stable observations over an agreed window, affected publication and writer
states are reconciled, and any unresolved gaps or degraded redundancy are
explicitly disclosed and assigned for follow-up. Publish a sanitized final
service update when applicable. Record root cause or mark it unresolved;
assign corrective actions, owners, and review dates. Review the procedure
after incidents and exercise it during the existing recovery drills.
A tabletop or CI test is not evidence of a completed production restore.
