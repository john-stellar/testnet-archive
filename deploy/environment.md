# Deployment environment validation

Run the applicable configuration preflight from the repository root using the
same environment and dependency profile as the service:

| Profile | Command | Checks |
| --- | --- | --- |
| Public inventory API | `python tools/validate-environment.py public-api` | Optional public, search, and evidence PostgreSQL connection strings; pool sizes, timeouts, and query budget |
| Retained download redirects | `python tools/validate-environment.py download` | Required HTTPS publication origin without embedded credentials, query, or path |
| Object storage | `python tools/validate-environment.py storage` | Explicit deployment, isolated bucket, region, HTTPS endpoint, and addressing style |

The inventory API validates its environment before opening pools or binding its
HTTP server. Optional database DSNs that are absent or empty leave their
features disabled, as before. Configured DSNs require the existing PostgreSQL
dependency profile and are parsed by libpq without opening a connection.
The download handler and storage factory share the corresponding preflight
validators.

The import worker currently uses command-line configuration, rather than its
own environment variables; retain its existing argument validation. The storage
profile checks only the selected deployment and ignores unselected settings.
A preflight exits nonzero for invalid settings. Errors identify the setting
without printing its value or the underlying DSN parser diagnostics.

These checks are offline and do not prove that credentials, network access,
database permissions, or external storage are operational. Use the existing
service health and readiness checks for those purposes. Supply deployment
credentials through the service's runtime environment or credential provider,
not checked-in files.

## Production storage catalog connectivity

Provision the dedicated PostgreSQL database and private production bucket with
their provider first. Apply the PostgreSQL migrations as the separate migration
identity, and grant the catalog runtime role only its required permissions.
Install the base and PostgreSQL dependency profiles. Configure
`TESTNET_ARCHIVE_STORAGE_ENVIRONMENT=production`, the existing production
bucket/endpoint settings, and `TESTNET_ARCHIVE_STORAGE_CATALOG_DSN` through
the private runtime environment. The DSN must explicitly identify its remote
host, database, and user, and specify `sslmode=verify-full`. Configure the
provider CA through the normal libpq trust configuration if needed. Supply
storage credentials through the SDK credential chain. Never put credentials
in command arguments, source files, or CI.

From the actual production runtime, before enabling remote publication, run:

```sh
python tools/catalog-storage.py check-production
```

The command verifies access to the migrated catalog table over certificate-
verified PostgreSQL TLS, releases that connection, and performs one bounded
listing request in the configured production S3 prefix over HTTPS. It does
not write data, create buckets or databases, print object names, or disclose
credentials in failures. A failed connection exits nonzero. Production
catalog commands also require verified database TLS. The local development
catalog commands keep their existing behavior.

A successful check proves connectivity and these read permissions only,
not write authorization, resource ownership, durable retention, or archive
completeness. Confirm the actual provider identities and production isolation
using the deployment runbooks before enabling writes. The existing local
SQLite worker is not migrated by this change. CI uses synthetic settings and
mocked service checks; it never accesses production resources.
