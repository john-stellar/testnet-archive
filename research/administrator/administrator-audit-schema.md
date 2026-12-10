# PostgreSQL administrator audit schema

Migration 0015 creates `administrator_audit` in the same private migration
schema as the other hosted database migrations. Use `archive_internal` in
the role-separated deployment, not the public projection schema.

The schema preserves the existing request audit vocabulary: server-generated
UUID request IDs, timezone-aware observation timestamps, fixed method and
route labels, the verified administrator principal, and typed decisions,
response status codes, and handler failures. It accepts multiple observations
for one request; order by identity within a request. Rejected authentication
has no principal. No free-form metadata, request bodies, headers, credentials,
or exception messages are stored. The currently supported principal is the
shared administrator identity; extend the schema deliberately if identity
or route vocabulary changes.

In the provisioned database, the internal schema has no default runtime
table grants. As the migration owner, grant only the audit reader/writer
permissions needed by the administrator service:

```sql
GRANT SELECT, INSERT ON archive_internal.administrator_audit TO archive_admin;
GRANT USAGE ON SEQUENCE archive_internal.administrator_audit_id_seq TO archive_admin;
```

Do not grant UPDATE, DELETE, TRUNCATE, or any access to the public API or
ingestion roles. The migration owner can still change records; this is not
tamper-proof storage. Apply retention and backup policies separately.

This migration establishes the PostgreSQL schema only; it does not switch
the existing SQLite audit writer, import historical SQLite records, or
implement atomic operation-level auditing. Those are separate integration
tasks. See [administrator audit logging](administrator-audit-log.md) and
[database roles](../postgres/postgres-roles.md).
