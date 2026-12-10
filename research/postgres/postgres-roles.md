# PostgreSQL database roles

Provision a dedicated, empty archive database with PostgreSQL 16 or later.
The local SQLite catalogs are unchanged; these controls are for the hosted
PostgreSQL deployment, not a replacement for existing SQLite authorization.
This repository does not provision a production database or access credentials.

Run the one-time bootstrap as a database provisioning administrator with
permission to create roles, own the database, and grant schema privileges:

```sh
psql -X -v ON_ERROR_STOP=1 --dbname=archive --file=deploy/postgres/roles.sql
```

Use an authenticated connection configured outside source control. The script
runs transactionally, revokes PUBLIC database and public-schema access, and
creates four non-login capability roles. Names are cluster-wide: use a separate
cluster per environment or adapt the role names consistently before provisioning.
Do not run the script on a shared database or against existing application
schemas; it intentionally fails on preexisting roles or schemas rather than
silently modifying them.

| Role | Published schema (`archive`) | Private ingestion (`archive_internal`) | Administrative control (`archive_control`) |
| --- | --- | --- | --- |
| `archive_api` | SELECT | None | None |
| `archive_ingestion` | SELECT, INSERT, UPDATE | Explicit grants only | None |
| `archive_migration` | Owner | Owner | Owner |
| `archive_admin` | SELECT | Explicit grants only | SELECT, INSERT, UPDATE, DELETE |

The API may query only deliberately public projections; never create
credential, raw private metadata, or administrative tables in `archive`.
Keep physical object location metadata and ingestion checkpoints in
`archive_internal`; keep job controls and private administration data in
`archive_control`. Private tables and sequences receive no automatic runtime
grants, so newly created migration history and internal metadata remain
inaccessible until deliberately granted. Grant only the operations each
worker requires. Grant narrower column or view privileges for sensitive
data as needed. The ingestion role cannot delete or truncate archive rows;
the administrative application role is not a database superuser or schema
owner. Its operational actions must still be authorized by the application.

Create a distinct login for each workload through the provider's identity
or secret-management mechanism. For example, after creating four login roles
with the indicated names (no passwords in SQL or Git):

```sql
GRANT archive_api TO archive_api_login;
GRANT archive_ingestion TO archive_ingestion_login;
GRANT archive_admin TO archive_admin_login;
ALTER ROLE archive_migration_login NOINHERIT;
GRANT archive_migration TO archive_migration_login WITH INHERIT FALSE;
GRANT CONNECT ON DATABASE archive TO archive_migration_login;
```

Runtime logins must inherit only their designated role, never own the
database or its objects, and never have other memberships, CREATEROLE,
CREATEDB, BYPASSRLS, replication, or superuser privileges. The migration
login explicitly uses `SET ROLE archive_migration` before every schema
migration; only that identity may run DDL. Use schema-qualified object names
(or an explicit trusted search path containing pg_catalog and the intended
schema). Objects created as any other owner do not inherit these default
ACLs. Keep migration credentials separate from API, ingestion, and
administrative services; never use the provisioning account at runtime.
Use verified TLS for remote connections and independent credential rotation.

## Integrate with the migration runner and storage catalog

For a fresh role-separated deployment, run the existing version-controlled
migration runner with the migration login and the private schema as the
trusted search path. For example, with libpq connection settings supplied
through the private runtime environment:

```sh
PGOPTIONS='-c role=archive_migration -c search_path=archive_internal,pg_catalog' \
  python tools/database/database_migrations.py
```

The baseline creates both the storage location table and the migration
history in the private schema. After applying migrations, connect as the
migration login, execute `SET ROLE archive_migration`, and grant only the
catalog permissions required by the runtime:

```sql
GRANT SELECT, INSERT ON archive_internal.archive_storage_objects TO archive_ingestion;
GRANT SELECT ON archive_internal.archive_storage_objects TO archive_admin;
```

Never grant runtime access to `archive_schema_migrations`. Configure
the ingestion and administrative catalog DSNs with a trusted search path
of `archive_internal,pg_catalog`, and the public API DSN with
`archive,pg_catalog`. Do not invoke the catalog's standalone initializer
from a runtime login. Future private tables need explicit reviewed grants,
including sequence USAGE when needed. See
[database migrations](../database/database-migrations.md) and
[PostgreSQL storage location catalog](postgres-storage-catalog.md).

For an existing installation, inventory ownership, existing grants and
memberships, and migrate objects to the appropriate schema under the migration
owner in a separately reviewed migration. Default privileges are not
retroactive. Revoke old direct grants and validate each workload with its
actual login before switching traffic. Routines are not executable by PUBLIC
when created by the migration role; grant execution only after reviewing the
routine and its search path. Explicitly review security-definer functions and
views for privilege escalation or private data exposure.

CI provisions disposable PostgreSQL 16 and 17 instances and verifies positive
and negative operations as separate login identities, including future
migration-created tables, the actual storage catalog baseline, migration
history isolation, sequence usage, role escalation, and schema DDL.
No production service, credentials, or database contents are used.
