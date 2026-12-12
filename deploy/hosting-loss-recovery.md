# Complete primary hosting loss recovery drill

The Database restoration CI workflow exercises a combined synthetic recovery
in a disposable PostgreSQL 16 service. It retains a verified archive copy
and independent digest pins, a PostgreSQL backup, a consistent SQLite job
queue snapshot, a commit-pinned infrastructure configuration ZIP, and a
representative frontend release file outside the simulated primary host.
It removes the primary directory and drops the uniquely named source
database before restoring. The drill checks exact artifact and manifest
digests, database rows and migration history, queue checkpoint resumption
without reprocessing completed objects, configuration digests and modes,
and reset-qualified public download resolution against a replacement origin.

This test models loss of primary state, not an actual provider account or
database cluster outage. The synthetic artifact is not consensus-authenticated
XDR; the frontend check is a byte check, and the download resolver is not a
live HTTP or DNS test. No real provider credentials or production resources
are used. A successful CI run does not certify operational recovery.

## Isolated operator drill

At least quarterly, and after material hosting changes, perform a recovery
exercise in a separately administered account and environment. Do not delete
or disconnect production resources to simulate loss. Assume primary hosting,
its database, queue disks, deployed code, release origin, DNS administration
access through that host, and local credentials are unavailable.

1. Retrieve the independently retained reviewed release revision, provider
   inventory, infrastructure ZIP and trusted digest, archive pin catalog and
   verified copy, database dump and trusted digest, and consistent SQLite
   catalog, queue, and audit snapshots. Obtain recovery identities from the
   independent secret-management process, never from the failed host. Record
   snapshot timestamps and the expected coverage and publication identities.
2. Provision a fresh isolated network, database, persistent worker volume,
   public origin, and API/frontend deployment from the retained release.
   Follow [infrastructure recovery](infrastructure-backup.md),
   [archive recovery](../research/backup-recovery.md), and
   [database restoration](../research/database/restoration.md). Restore private
   SQLite files using verified consistent snapshots; do not expose them at
   public endpoints. Reconcile discrepancies between snapshot times before
   admitting any new work.
3. Keep writers disabled while validating restored data, permissions, ingress,
   migration compatibility, retained and published coverage, representative
   permanent links, public download bytes and digests, and absent/unavailable
   responses. Use candidate hostnames rather than changing production DNS.
   Exercise an authorized disposable import from its saved checkpoint and
   verify worker heartbeats and independent monitoring/alert delivery.
4. Record start and finish times, snapshot identities, observed data loss,
   coverage gaps, failed checks, operator, costs, and measured recovery time.
   Do not mark the drill passed unless every required component is restored
   and independently validated. Missing backups or recovery access are failures,
   not empty archives. Record corrective actions and repeat failed stages.
5. Production cutover requires separate approval, verified TLS and DNS,
   preservation of permanent URL identities, and fencing of all old writers.
   Re-establish independent preservation copies before declaring redundancy
   restored. Tear down only the explicitly designated disposable environment.

The live exercise, recovery access, provider provisioning, and actual recovery
time and recovery-point measurements remain operator-owned.
