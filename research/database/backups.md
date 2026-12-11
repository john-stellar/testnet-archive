# Automated PostgreSQL database backups

This complements the [object backup runbook](../backup-recovery.md): it protects
the hosted PostgreSQL database, including private ingestion and control
schemas, migration history, sequences, ownership, and ACLs. It does not
copy raw Galexie objects, separate SQLite catalogs, cluster-wide roles,
tablespaces, server configuration, or WAL. Use an independent provider's
physical backups/PITR if the recovery objective requires it.

## Configure and enable

On the persistent archive Linux host, install PostgreSQL client utilities
at least as new as the server major version (prefer the matching version).
Use a dedicated read-only backup identity with CONNECT and sufficient
access to dump every relevant schema, table, and sequence. Review row-level
security and large objects with the database administrator: an incomplete
dump must fail rather than silently filter rows. Do not reuse the API login,
grant runtime migration privileges, or put passwords in Git or command lines.

Configure a private libpq service definition and password file or other
operator-managed authentication, with verified TLS for remote databases.
Set exactly one of PGSERVICE or PGDATABASE (and explicit host, port, and
user when using PGDATABASE). Set PGCONNECT_TIMEOUT to bound connection
attempts. The service file must be outside the checkout. For the systemd
timer, create the private configuration directory and set
PGSERVICE=archive-backup in ~/.config/testnet-archive/db-backup.conf.
That service name is illustrative; point it at the intended archive database.
Keep the password in the protected libpq credential source, not this file.

Install the new user units alongside the existing collection units:

```sh
install -m 0644 deploy/systemd/testnet-archive-db-backup.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user start testnet-archive-db-backup.service
systemctl --user status testnet-archive-db-backup.service
systemctl --user enable --now testnet-archive-db-backup.timer
systemctl --user list-timers
```

The persistent timer runs daily at 02:45 UTC, with one catch-up after
missed events. Enable lingering as described in the systemd deployment
README. The user service's private StateDirectory normally resolves to
~/.local/state/testnet-archive-db-backups. Put this on protected persistent
storage, preferably a separate failure domain from the database. Do not use
an ephemeral CI runner or public artifact hosting for actual database dumps.
For manual operation, create a private (0700), operator-owned directory
and set libpq configuration before running:

```sh
python tools/database/backup.py --output /mnt/private-db-backups
```

The utility uses pg_dump's consistent single-database snapshot and custom
format. It computes SHA-256 and length, reads the entire archive through
pg_restore into discarded SQL, and publishes a private UTC-named directory
with archive.dump and manifest.json only after both succeed. Files and
directories are synchronized before publication. The lock prevents
overlapping jobs in the same output root; older snapshots are not replaced
or pruned. Use a trusted local filesystem supporting flock, atomic rename,
and fsync. A hard interruption can leave a hidden .incomplete-* directory;
do not treat it as a snapshot. Inspect and remove abandoned staging only
when no backup process is active.

The PostgreSQL snapshot retention policy keeps the newest successful snapshot
for each of the last 35 UTC calendar days and the newest snapshot in each of
the current and preceding 11 UTC months. See
[the backup retention policy](../backup-retention.md) for all backup classes.

Review the local retention plan before applying it:

    python tools/database/retention.py --backup-root /mnt/private-db-backups --verified-copy-root /mnt/independent-db-backups
    python tools/database/retention.py --backup-root /mnt/private-db-backups --verified-copy-root /mnt/independent-db-backups --apply

The first command is read-only. The second removes only eligible local
snapshots whose exact dump and manifest have been verified in the independent
copy root. The copy root must be private, separately administered, encrypted,
and outside the primary backup root. Missing copies stay on the primary host;
mismatched or malformed copies fail closed. The utility never deletes remote
copies or historical archive objects.

## Monitor and preserve

Monitor the journal, nonzero unit status, age of the latest successful
snapshot, backup duration, and free capacity. Use [database disk consumption
monitoring](disk-monitoring.md) for the active database's allocated bytes;
monitor the backup destination's free filesystem capacity separately. A
missed or failed timer does not establish that the database is backed up.
Client errors are intentionally redacted in the journal; diagnose on a
protected operator terminal without exposing connection details. A
post-publication filesystem synchronization error may leave a candidate
directory; verify it before treating it as durable.

Replicate complete snapshots and independently retained digests to encrypted,
access-controlled storage in a separate administrative failure domain.
Choose a retention and rotation policy only after verifying redundant copies;
this tool never deletes successful snapshots. Backups include sensitive
administrative data: restrict access and use encryption at rest and in
transit. Record the database identity and PostgreSQL version separately in
the operator's inventory. Preserve role definitions and tablespace setup
through the deployment runbook and provider's separate protected backups.

## Validate recovery

Compare the archive byte count and SHA-256 against the independently retained
manifest. Recreate required roles and tablespaces on an isolated, compatible
cluster, create a fresh empty recovery database, then restore using the
appropriate authorized recovery identity:

```sh
pg_restore --exit-on-error --no-password --dbname=archive_recovery /path/to/archive.dump
```

Never point this command at the active database. Check migration history,
expected reset ranges, counts, ownership, ACLs, and application behavior
before switching traffic. The automated format check is not a restore test.
CI restores a real synthetic database into a separate fresh database and
checks byte values, unsigned ledger bounds, and sequence state. Periodically
perform a full operator recovery drill; measure recovery time and recovery
point rather than assuming a daily timer meets an SLA.

Disable only the backup timer with
`systemctl --user disable --now testnet-archive-db-backup.timer`.
This does not remove backups. Production configuration, storage provisioning,
offsite replication, and live recovery drills remain operator responsibilities.
