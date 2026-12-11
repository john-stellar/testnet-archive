# Version-controlled PostgreSQL migrations

The hosted archive database uses ordered SQL files under
`migrations/postgresql/`. Run the migration command before starting a new
release's PostgreSQL workers. Existing SQLite discovery and import-job
databases are separate and are not converted by this command.

Install the pinned PostgreSQL driver:

```sh
python -m pip install -r requirements-postgres.txt
python tools/database/migrations.py
```

Supply the intended database, host, port, and user through standard libpq
runtime configuration. Use TLS certificate verification for remote databases
and an operator-managed credential source; never put credentials in migration
files, shell history, or Git. Use a dedicated schema and a migration identity
authorized to change it, with a trusted search path containing that schema
and no untrusted writable schemas. Restrict runtime identities to the
necessary data privileges, not migration-table writes or schema DDL.

The runner acquires a database-scoped transaction advisory lock, checks
the exact ordered prefix of applied names and SHA-256 digests, applies
pending migrations, and records them in `archive_schema_migrations`.
Every invocation either commits the entire pending batch or rolls back.
A second invocation with unchanged files performs no migrations. An unknown,
missing, reordered, or modified historical migration fails closed. Do not
edit an applied migration; append the next four-digit sequential SQL file.
Migration files are reviewed trusted SQL and must not issue transaction
control statements or operations requiring autocommit. Back up and test the
database before deployment; use a new forward migration for corrections.

Migration 0001 establishes the storage-location catalog schema. It is
compatible with the same table and index created by the standalone catalog
initializer, so a known compatible legacy installation can be baselined
without deleting rows. Before baselining an existing database, compare its
table, constraints, and indexes with 0001; IF NOT EXISTS does not validate
arbitrary legacy schema drift. The checksums verify migration history, not
the current physical schema or the integrity of archive data.

The PostgreSQL service CI tests fresh installation, legacy data preservation,
repeat runs, additive upgrades, tampered history, and transaction rollback.
No production database is provisioned or migrated by CI.

## Automated release deployment

The [Deploy database migrations workflow](../../.github/workflows/deploy-database-migrations.yml)
applies the exact checked-out main revision on migration or runner changes, or
on an explicit main-branch dispatch. It is disabled until the operator sets
the repository variable `ARCHIVE_AUTO_MIGRATIONS` to `true`. It never runs
against a pull request, and concurrent release runs do not cancel an active
migration. The runner's database advisory lock also serializes direct runs.

Before enabling it:

1. Provision the dedicated production database, migration login, and private
   schema using the [role separation instructions](../postgres/roles.md).
   Review compatibility with the deployed API and workers, validate a backup
   and recovery procedure, and test the release against a separate database.
2. Create the GitHub environment `archive-migrations-production`, restrict
   deployment to main, and require an authorized reviewer who verifies the
   release revision, migration CI, backup, and maintenance window. Prevent
   self-review and administrator bypass where supported.
3. In that environment set `ARCHIVE_MIGRATION_HOST`,
   `ARCHIVE_MIGRATION_PORT`, `ARCHIVE_MIGRATION_DATABASE`, and
   `ARCHIVE_MIGRATION_LOGIN` to the explicit production target. Supply
   `ARCHIVE_MIGRATION_PASSWORD` as an environment secret, never a repository
   secret. Use a network-reachable hostname with a certificate trusted by
   libpq's system trust store. Do not expose a private database merely to
   accommodate hosted runners; use an appropriately isolated runner if needed.
4. Enable the repository variable only after the environment controls and
   target are reviewed. Dispatch the workflow on main to validate the initial
   deployment. Require its successful completion before releasing services
   that depend on the new schema.

The deployment-only runner requires every connection field, verified TLS,
the expected database and session login, the effective migration role, and
the trusted private schema owned by that role before any DDL. The password is
passed only to the migration step, never as a command-line argument. A failed
connection, target guard, history check, or migration fails the workflow.
Retry the same reviewed release after resolving the cause; do not edit applied
migrations or roll back by deleting migration history. Disabling the repository
variable stops subsequent automated runs, not an already executing migration.
No hosted database or GitHub environment is provisioned by this repository.

CI exercises the deployment guard and the complete migration sequence using
a disposable PostgreSQL service, including wrong target rejection and a no-op
retry. It does not receive production credentials or contact the live database.

## Import jobs and batch processing

The import-job migration creates private `import_jobs` and `import_batches`
tables. A job records the confirmed inventory scan identifier, queue state,
object count, and next whole-object checkpoint. Each batch records its
zero-based position, reset-qualified source object, ledger bounds, size, state,
and attempt count. Repeated imports may refer to the same source object in
different jobs; duplicate positions or source objects within one job are rejected.
The composite foreign key prevents out-of-range positions and orphan batches.
Job deletion is restricted while batch history exists.

Queue writers must insert the complete plan and its job in one transaction,
and advance the job checkpoint together with successful batch processing in
one transaction. The database does not infer completion from batch rows or
enforce state-transition sequences; worker code must enforce these semantics.
Scan IDs reference the PostgreSQL source inventory, while batches retain
snapshot metadata independently of subsequent inventory observations. Runtime SQLite
stores are unchanged; this migration does not backfill them or switch workers
to PostgreSQL. The migration service tests these constraints and repeat runs.

## Upgrades with previously imported history

The migration CI suite upgrades a populated version-13 schema through the
verification, audit, contract-asset, and muxed-account migrations, then through
all later repository migrations. Fixtures include two resets sharing ledger
sequences and transaction hashes, ordered events and repeated topics, opaque
payload bytes, unsigned numeric boundaries, provenance, and completed import
checkpoints. The tests compare every previously existing column and row
(including migration checksums and timestamps), verify that a retry is a no-op,
and inject a late failure to prove that pending changes roll back without
altering imported history.

The separate ledger-ingestion CI suite also imports valid synthetic Galexie
batches using the real writer before running the migration upgrade. It
compares the original batch metadata and exact ledger XDR, checks ordered
transaction reads across both resets, and retries the imports after upgrading.

These tests use disposable PostgreSQL schemas, not production data or
credentials. The SQL fixtures exercise storage constraints, not consensus
authenticity. Intentional future transformations of existing history must
explicitly update the preservation assertions with their documented invariants.
