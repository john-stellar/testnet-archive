# Administrator authentication

The public static explorer stays anonymous. A separate server-side WSGI application in `tools/admin/admin_auth.py` authenticates administrator API requests. It does not put credentials in the public web directory, create browser sessions, or use the archive data as an identity source.

## Provisioning

An operator must generate a random 256-bit credential (64 lowercase hexadecimal characters), for example with Python's `secrets.token_hex(32)` in a private environment. Compute SHA-256 of the ASCII token and inject the lowercase hexadecimal digest as `TESTNET_ARCHIVE_ADMIN_TOKEN_SHA256` through the server's protected runtime configuration. Keep the raw token only in the administrator's credential manager. Never use a password, a committed token, a sample test credential, or a client-side environment variable. Missing or malformed configuration prevents application startup.

Set `ARCHIVE_ADMIN_ACCOUNTS` to `administrator` only if the operator explicitly authorizes the verified administrator principal. An absent or empty allowlist denies all administrative requests even with a valid token. See [account authorization](../admin/admin-authorization.md) for details.

Set `TESTNET_ARCHIVE_ADMIN_AUDIT_DB` to an absolute path for a persistent SQLite database outside the repository and public web root. Use a private, administrator-service-owned directory and persistent storage; see [administrator audit logging](administrator-audit-log.md). A missing audit path prevents startup.

Deploy the WSGI factory `admin_auth:create_app()` with an appropriate production WSGI server, for example an operator-managed Gunicorn installation:

```sh
gunicorn --chdir tools --bind 127.0.0.1:8001 'admin_auth:create_app()'
```

Place the service behind a trusted HTTPS reverse proxy, isolated from direct external access. Route the administrative API to this service, not the public static server. Configure the WSGI server to set `wsgi.url_scheme` to HTTPS only for verified TLS connections or trusted proxy information. Strip incoming forwarding and asserted-identity headers at the proxy; do not trust arbitrary clients' forwarding headers. Apply request size limits, rate limits, and appropriate access restrictions there. Do not log Authorization headers or request bodies, and never put the credential in a URL or shell history. Use a separate secret delivery mechanism for production and testing.

## Authentication contract

Send `GET /admin/whoami` over HTTPS with `Authorization: Bearer <token>` using a client that obtains the token securely. A valid request from an explicitly allowed principal returns HTTP 200 and JSON `{"authenticated":true,"principal":"administrator"}`. Missing, malformed, or incorrect credentials return 401 with a Bearer challenge. Authenticated but unlisted principals and insecure requests return 403, and credentials in query strings are never accepted. Only the built-in UTC range preview and ledger range resolver accept their respective noncredential query parameters. All responses are non-cacheable. The server compares a fixed-length digest using a constant-time comparison and never returns the credential.

The factory rejects requests outside the exact `/admin` namespace before
authentication or audit processing. Every request within that namespace passes
through `protect_admin` and then `require_administrator` before routing.
See [service isolation](../public/public-service-isolation.md) for the deployment boundary. Future administrative handlers must remain inside both boundaries; they receive a verified `REMOTE_USER` and `AUTH_TYPE`, not the raw Authorization header. Do not use the unwrapped internal router as a deployment entry point. The public explorer does not receive a credential or gain administrative privileges.

This is one operator-controlled administrator identity with explicit per-request bearer authentication, not multi-user account management, MFA, or a browser login/session system. There is no public registration. To revoke or rotate a token, replace the configured digest and restart every administrator worker; the previous token is then rejected. Production deployment, credential provisioning, browser session management, and finer-grained authorization are separate operational or implementation tasks.

The existing Python unittest CI matrix runs the network-free authentication tests using synthetic credentials and WSGI validation.

## Import dashboard

Route `GET /admin/imports` to the same protected WSGI service. Use an HTTPS client that supplies the administrator Authorization header and is explicitly allowlisted; ordinary unauthenticated browser navigation is rejected until a browser session mechanism is provided. The page is server-rendered HTML, excluded from the anonymous static explorer, with a hash-restricted script for [individual ledger range selection](../imports/import-range-selection.md), no form submission, and no import side effects.

To show the latest complete source inventory, set `TESTNET_ARCHIVE_SOURCE_INVENTORY_DATABASE` to the existing SQLite source-object catalog maintained by `tools/persist-source-objects.py` or its scheduled refresh. Grant the administrator worker read access only. An unset setting or absent completed scan displays an explicit unavailable state; a database read failure returns 503 without exposing the path or database error. A completed scan with no objects is reported separately. Counts, compressed sizes, and observed ledger bounds describe source listing observations, not imported or contiguous coverage. Job submission and deployment are separate tasks.

Unsafe administrator requests additionally pass through the [CSRF guard](../admin/admin-csrf.md) after bearer authentication and before routing. Set `ARCHIVE_ADMIN_ORIGIN` to the exact trusted HTTPS browser origin if browser mutations are needed. The explicit non-browser bearer API remains usable without that setting; browser/session mutations fail closed by default.

### Approximate UTC import selection

The read-only `/admin/imports/time-range` page accepts an inclusive UTC start and end, at second precision, and selects whole currently listed source objects whose observed ledger close-time bounds overlap the interval. This is not a guarantee that every ledger within the interval is present. Objects without matching timestamp metadata are counted separately and never guessed from reset dates, capture times, scan times, or S3 modification times. The preview does not enqueue work.

Generate a private catalog from local byte- and sequence-checked Galexie exports:

```sh
python3 tools/publish/publish-import-timestamps.py /path/to/archive > import-timestamps.json.tmp && mv import-timestamps.json.tmp import-timestamps.json
```

Set `TESTNET_ARCHIVE_IMPORT_TIMESTAMPS` to the resulting file (read-only to the administrator worker), alongside the existing inventory database. The publisher refuses failed audits, excludes non-Galexie exports, and preserves reset, exact source key, ledger bounds, compressed size, and decoded close-time bounds. Refresh after collecting additional exports or observing upstream changes. Matching size and identity do not independently authenticate current upstream bytes. Unknown metadata remains unknown; a missing catalog is not a zero-match result. The preview displays at most 200 candidates; narrow the interval to inspect more. The GET form accepts only start/end parameters; authentication remains header-based, and ordinary unauthenticated browser navigation is rejected.
