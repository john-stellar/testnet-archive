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
