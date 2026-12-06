# PostgreSQL database restoration

Recover a database into a new, isolated PostgreSQL database rather than
overwriting a running archive. This is logical restoration, not physical
point-in-time recovery or restoration of the Stellar network.

## Prepare and restore

Use a compatible PostgreSQL client and server (CI uses version 16). Retain a
complete custom-format database dump and an independently authenticated
SHA-256 digest. For a trusted source, a typical capture is:

```sh
pg_dump --format=custom --no-password --file=archive.dump
sha256sum archive.dump
```

Store the dump and digest separately in protected backup storage. Do not
compute a new expected digest from an untrusted recovery copy. Dumps may
contain sensitive metadata; restrict their access and encrypt storage.
This utility accepts only trusted dumps: PostgreSQL restore can execute SQL
from a dump with the privileges of the recovery operator.

Provision an isolated recovery cluster with compatible extensions,
roles, and locale/encoding settings before restoration. Global objects
(roles and tablespaces) and database-level configuration are not included
in this database-only restore; provision them separately from trusted
configuration. The tool preserves object ownership and ACLs rather than
silently stripping them. Use a recovery identity with the necessary
CREATEDB and object/role privileges, and standard libpq configuration
(PGHOST, PGPORT, PGUSER, TLS verification, and an operator-managed
credential source). Do not pass passwords or connection strings as command
arguments.

```sh
python tools/restore-database.py archive.dump \
  --expected-sha256 "$PIN" --target-database archive_recovery
```

The maintenance database defaults to `postgres` and may be changed with
`--maintenance-database`. Names must be simple lowercase identifiers.
The command copies and hashes the dump in a private temporary directory
(requiring sufficient space), validates the custom archive's table of
contents, creates a new database from template0, and restores in one
transaction with exit-on-error. It refuses existing databases; it does not
drop, clean, or recreate them. Ensure the recovery environment is controlled
and inaccessible to runtime writers during the operation. A failed restore
leaves any newly created database quarantined for manual inspection and
cleanup. A hard kill may also leave a staged dump or an unverified target.
Never treat an existing candidate as a completed recovery.

## Validate before cutover

- Verify migration history against the release that produced the backup;
  inspect the ordered names and checksums before applying any upgrades.
- Compare independently retained row counts, reset/ledger ranges, archive
  provenance, representative raw XDR bytes, constraints, and sequence values.
  Reconcile database references with separately restored object storage.
- Confirm ownership, grants, runtime access, database configuration, and
  application read behavior; run ANALYZE as appropriate.
- Record the backup digest, target, versions, recovery elapsed time, and
  verification outcome. Switch configuration only after approval. Retain
  the old database and the verified backup until recovery is accepted.

The database restoration CI workflow captures a migrated disposable database,
restores it to a fresh target, checks data, migration history, binary payloads,
identity sequences, constraints, source preservation, and refusal to
overwrite. It also exercises checksum rejection and failed transactional
restoration. Production recovery, role provisioning, object-store recovery,
and cutover remain operator-controlled.
