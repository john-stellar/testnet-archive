# Redundant backup and recovery runbook

Keep a working archive and two independently administered preservation copies.
The public Galexie bucket is a collection source, not a backup under our
control. Testnet resets start separate data stores; preserve the exact
reset-specific keys, compressed exports, and serialized manifests. See the
[Galexie format](https://developers.stellar.org/docs/data/indexers/build-your-own/galexie/data-lake-format)
and [storage evaluation](durable-object-storage.md).

## Establish independent copies

1. Freeze a collection snapshot (stop writers or use a read-only snapshot).
   Retain the complete [independent pin catalog](independent-archive-digests.md)
   and its exact SHA-256 outside both preservation accounts. Record the
   catalog digest, date, object count, bytes, and expected reset coverage.
   A missing catalog entry is not evidence that history never existed.
2. Configure one hot preservation location (e.g. B2) and a separate provider
   and administrative account for the second (e.g. R2 or S3). Keep recovery
   credentials offline and separate from the collector; configure MFA,
   least-privilege writers, read-only recovery access, retention protection,
   billing alerts, and sufficient recovery funds. Keep the catalog and
   credentials recoverable if either provider account disappears. Do not
   store credentials in this repository.
3. Create a verified candidate from the frozen source on a different volume.
   With a trusted catalog and its independently retained digest:

```sh
python3 tools/replicate-archive.py ./backups /mnt/preservation/candidate \
  --pins /trusted/pins.json --expected-pins-sha256 "$PIN"
```

The destination must not exist, and its parent must exist and be controlled
by the operator. The command streams only catalogued artifact/manifest
pairs, preserves their paths and exact bytes, verifies both source and
destination, and exits nonzero on failure. It removes a failed candidate
on ordinary exceptions; after a hard kill or power failure, treat any
remaining candidate as incomplete until independently verified. It is not
a filesystem snapshot or a cloud durability guarantee. Never run it in
a directory writable by untrusted users.

4. Upload that candidate to separate immutable snapshot prefixes identified
   by the catalog digest. For example, with two already configured **hot**
   rclone remotes and their independently administered buckets:

```sh
rclone copy --immutable /mnt/preservation/candidate "hot:archive/snapshots/$PIN"
rclone copy --immutable /mnt/preservation/candidate "secondary:archive/snapshots/$PIN"
```

Check the exit status of each command separately. Never use sync, move, or
automatic deletion. Keep prior snapshot prefixes and catalog versions. The
`--immutable` flag is a client-side guard, not provider-enforced object lock.
For cold storage, follow the provider's restore/tier workflow before readback
and budget for retrieval, temporary copies, and egress. Completed archive
objects and verified preservation copies are retained indefinitely; do not
enable lifecycle expiration. See the [backup retention policy](backup-retention.md)
for archive, database, and infrastructure backup schedules.

5. Download each copy into a separate, empty staging directory and verify
   the complete catalog independently, not only provider ETags:

```sh
rclone copy --immutable "hot:archive/snapshots/$PIN" /mnt/recovery/hot-candidate
python3 tools/archive/pins.py /mnt/recovery/hot-candidate \
  --pins /trusted/pins.json --expected-pins-sha256 "$PIN"

rclone copy --immutable "secondary:archive/snapshots/$PIN" /mnt/recovery/secondary-candidate
python3 tools/archive/pins.py /mnt/recovery/secondary-candidate \
  --pins /trusted/pins.json --expected-pins-sha256 "$PIN"
```

Only record a snapshot as redundant after both readbacks succeed. Keep
reports with the catalog digest, provider and prefix, timestamp, bytes,
verification result, and operator. Do not publish an incomplete candidate
or delete the only verified copy.

## Recover from loss or corruption

1. Stop publication/collection to the affected root; isolate it without
   modifying or deleting its evidence. Retrieve the last independently
   trusted catalog and catalog digest, not a freshly computed expected hash.
2. Download the corresponding snapshot prefix from one surviving provider
   to a fresh directory. For Glacier or another offline tier, request a
   restore first, wait for availability, and record the restore window.
   Verify the downloaded candidate with the pin verifier. If verification
   fails, quarantine it and try the independent copy; do not regenerate
   missing manifests or change the expected hashes to make a restore pass.
3. Use the verified candidate as the source of a new working archive:

```sh
python3 tools/replicate-archive.py /mnt/recovery/hot-candidate ./restored-backups \
  --pins /trusted/pins.json --expected-pins-sha256 "$PIN"
python3 tools/testnet/archive.py audit ./restored-backups --verify-sequences
```

Check both exit statuses. Compare coverage with the retained inventory,
   and document unpinned/newer data and historical gaps separately. Byte
   verification is not consensus authentication; sequence auditing adds
   structural verification, not independent consensus evidence.
4. Switch the serving/collection configuration only after successful
   verification. Retain the failed source and reports until reviewed.
   Rebuild the lost preservation copy in a separate failure domain, then
   independently read back and verify it before declaring redundancy restored.

## Operating cadence and acceptance

- After every collection snapshot, replicate and verify both copies. Alert
  on failure, missing objects, or a stale last-successful snapshot.
- Monthly, restore a representative reset-specific subset using an
  independently retained catalog for that subset. Quarterly, perform a
  full snapshot recovery into fresh storage from each provider in turn.
  Record elapsed time, verified coverage, and actual cost, and test access
  without the primary account. Use the recovery objectives below to assess each drill.
- Treat the objectives as operational targets, not measured service levels.
  CI exercises the local copy/restore path, including loss of the primary,
  corrupt replicas, tampered catalogs, and failed destination writes.
  Actual remote provisioning, readbacks, alerting, and recovery drills
  require operator-owned storage accounts and are not performed by CI.

## Recovery point and recovery time objectives

These initial operational objectives apply to loss of a primary host or
storage account, including detection, verification, and safe cutover. They
are not a service-level guarantee. The deployment operator owns the targets
and must reassess them after material changes in archive size, restore
throughput, provider tiers, or dependencies.

| Recovery scope | Maximum recovery point (RPO) | Maximum recovery time (RTO) |
| --- | --- | --- |
| Historical archive objects, manifests, and independent pins | 24 hours of newly captured data; no loss of previously preserved history | 72 hours for full verified recovery |
| PostgreSQL data, ingestion state, and control schemas | 48 hours | 24 hours |
| Infrastructure templates and deployment inventory | 7 days; capture each reviewed change | 8 hours |
| End-to-end public explorer and API | No additional loss beyond the applicable data objectives | 72 hours |

Measure RPO from the onset of loss to the capture time of the newest
consistent, independently verified recovery point available in a surviving
failure domain, not the time a copy finished uploading. For archive data,
also record the last verified ledger and gaps for every affected reset;
a reset does not erase earlier history or excuse missing coverage. The
24-hour window is a replication lag budget for new captures, not permission
to discard previously preserved data. Upstream data that was never captured
must be reported separately and may be irretrievable.

Measure RTO from the onset of service disruption or data loss to verified
restoration of the affected scope, including detection, provisioning,
transfer, cold-tier retrieval, validation, and safe cutover. For a drill,
use the simulated incident start. Record unknown onset or capture times as
unknown (not zero); an unverified or unknown result cannot demonstrate
compliance. The end-to-end objective includes the critical path through
dependent restores, not a fresh 72-hour clock after each component.

### Backup cadence and escalation

- Complete archive replication and independent readback within 24 hours of
  capture and monitor the age of any outstanding unprotected captures.
- Run the [daily PostgreSQL backup](database/backups.md) and verify an
  independent copy after each successful dump. The 48-hour objective allows
  limited scheduling and transfer delay, not repeated missed runs. A daily
  timer alone does not establish RPO; use provider PITR or more frequent
  backups if the target cannot be met.
- Follow the [weekly infrastructure backup](../deploy/infrastructure-backup.md)
  and after-change export process, including the separate deployment inventory
  and authorized credential recovery process.
- Check backup ages, verification failures, and restore capacity against the
  targets; alert immediately on a missing or failed scheduled backup, a
  missing verified copy, or a projected breach. Review transfer capacity and
  retrieval delays before relying on cold storage. Retain all existing
  [backup retention safeguards](backup-retention.md).
- During an incident, notify the deployment operator, record the affected
  scopes and remaining recovery budget, and escalate predicted or actual
  breaches. Never skip integrity, ownership, access-control, or coverage
  checks to meet a deadline. Report degraded or incomplete recovery as such.

### Recovery evidence and review

Use the existing archive, database, and infrastructure restore procedures
for quarterly drills. Record the incident or drill identifier, UTC onset,
snapshot capture and independent verification times, identities and digests
of restored snapshots, reset-qualified coverage, restoration and cutover
times, measured RPO/RTO per scope, pass/fail/unknown against the targets,
and the owner and due date of any corrective action. For end-to-end recovery,
verify representative permanent historical links and public queries as well
as the [public service probes](public/service-monitoring.md); a passing
liveness check alone is not restoration of archive access.

The operator must verify that live backup schedules, independent copies,
recovery credentials, and sufficient capacity exist. Synthetic CI restores
exercise correctness, not production transfer rates or disaster recovery
timings. Review results quarterly and after incidents; do not mark the
objectives achieved until measured evidence supports them.
