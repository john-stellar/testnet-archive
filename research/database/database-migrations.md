# Version-controlled PostgreSQL migrations

The hosted archive database uses ordered SQL files under
`migrations/postgresql/`. Run the migration command before starting a new
release's PostgreSQL workers. Existing SQLite discovery and import-job
databases are separate and are not converted by this command.

Install the pinned PostgreSQL driver:

```sh
python -m pip install -r requirements-postgres.txt
python tools/database/database_migrations.py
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
