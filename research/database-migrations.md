# Version-controlled PostgreSQL migrations

The hosted archive database uses ordered SQL files under
`migrations/postgresql/`. Run the migration command before starting a new
release's PostgreSQL workers. Existing SQLite discovery and import-job
databases are separate and are not converted by this command.

Install the pinned PostgreSQL driver:

```sh
python -m pip install -r requirements-postgres.txt
python tools/database_migrations.py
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
