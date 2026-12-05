# Administrator audit logging

Configure `TESTNET_ARCHIVE_ADMIN_AUDIT_DB` alongside the administrator service's runtime authentication settings. Use an absolute path inside a private, service-owned persistent directory outside the public web root and repository. The service creates the SQLite file with private permissions, refuses nonregular or group/world-accessible files on POSIX, and fails startup without an audit database. Protect the directory and SQLite sidecars as well; do not share the database with the public inventory API.

The authentication boundary records rejected requests before replying and records successful authentication before invoking the protected application. Each event commits separately, with a server-generated request identifier, UTC timestamp, verified principal (null for rejected authentication), allowlisted HTTP method and registered static route, event type, and status or fixed reason when applicable. The import namespace is recorded as the fixed label /admin/imports, without job identifiers or other path parameters. Unknown paths and methods are replaced with fixed labels; no request bodies, query strings, cookies, credentials, credential digests, client-asserted identities, or exception messages are stored.

For example, use a private operator connection to inspect:

```sql
SELECT observed_at_utc, request_id, principal, method, route, event, status, reason
FROM administrator_audit
ORDER BY id;
```

An `authenticated` row means the authentication boundary accepted the credential, not that account authorization or a mutation succeeded. The subsequent response records allowlist denials as HTTP 403. A `response` records the HTTP status supplied to WSGI; a later `error` can indicate a streaming or handler failure. A missing response may indicate interruption or audit failure. A failed pre-dispatch audit write prevents dispatch. This is request-level auditing, not an atomic transaction log of future database mutations: integrate those mutations with their own durable operation-level audit records when implemented. Register new static route labels in the audit module rather than recording arbitrary URL paths.

The application only appends records, but a database owner can modify or delete them. Keep restricted backups or export to a separately controlled log destination for stronger tamper resistance. Set retention, monitoring, and backup policy before production deployment. A shared bearer credential identifies the configured administrator principal, not distinct human operators. Never expose the audit database through the anonymous explorer.
