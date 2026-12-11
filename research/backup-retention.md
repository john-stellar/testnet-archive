# Backup retention policy

This policy separates irreplaceable historical archive data from operational
database and infrastructure snapshots. Retention is measured in UTC.

## PostgreSQL database snapshots

Keep the newest successful snapshot for each UTC calendar day in the most
recent 35 calendar days, plus the newest successful snapshot in each of the
current and preceding 11 UTC calendar months. The monthly points supplement
the daily window; overlapping points are stored only once.

Before removing any local snapshot, preserve an exact copy in a separately
administered, encrypted storage failure domain. The copy must include both
archive.dump and manifest.json, and its bytes must pass SHA-256 and size
verification. Keep the independent copies for at least the same 35-day and
12-month schedule. Do not rely on the primary host, a CI runner, or the
database itself as the only backup location.

The retention utility is deliberately a dry run unless --apply is supplied.
It requires a private, operator-owned backup directory, takes the same lock as
the backup writer, validates every managed snapshot, and compares each
eligible local snapshot with its same-named independent copy. Missing copies
remain blocked; malformed or mismatched copies fail closed before deletion.
It deletes local snapshots only. It never deletes independent copies,
incomplete staging directories, archive objects, or unknown directory names.

Review the plan first:

    python tools/database/retention.py --backup-root /mnt/private-db-backups --verified-copy-root /mnt/independent-db-backups

Apply only after confirming that the copy root is separately administered,
encrypted, and contains the verified snapshots:

    python tools/database/retention.py --backup-root /mnt/private-db-backups --verified-copy-root /mnt/independent-db-backups --apply

A missing or stale independent copy is a reason to retain the local snapshot,
not to weaken verification. Keep the latest successful local snapshot even
when older snapshots become eligible. Investigate and verify any failed
backup or retention run before retrying.

## Historical archive preservation copies

Retain completed archive objects, manifests, independent pin catalogs, and
verified preservation snapshots indefinitely. Do not configure current-object
or noncurrent-version expiration for archive buckets or snapshot prefixes.
Keep bucket versioning enabled, deny deletion and lifecycle changes to runtime
identities, and review provider-side policies periodically. Place expiring
scratch data in separate buckets. The archive retention check in
research/storage/retention.md verifies the required S3 safeguards; it does
not provision storage or make a bucket immutable against administrators.

## Infrastructure configuration snapshots

Retain GitHub Actions infrastructure artifacts for 90 days. Export each
successful weekly snapshot, and every reviewed infrastructure change, to
separately administered versioned storage. Keep the last known-good production
configuration and at least 90 days of weekly independent snapshots. Retain
the digest separately, and alert when a scheduled run fails or the independent
copy is more than seven days old. These artifacts contain reviewed non-secret
templates only; they are not database, archive, or secret backups.

## Review and recovery

Audit backup age, copy verification, storage capacity, and retention settings
monthly. Restore a representative database snapshot quarterly into an empty,
isolated database, and perform quarterly full archive recovery drills from
each preservation provider. Record the snapshot identity, digest, coverage,
elapsed recovery time, and unresolved gaps. Provider-side retention, encryption,
billing, access controls, independent storage provisioning, and live recovery
drills remain operator responsibilities.
