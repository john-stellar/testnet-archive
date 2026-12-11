# Public service monitoring

The Public service monitoring workflow samples the production static explorer
every 15 minutes and on manual dispatch. Each run independently checks the
homepage, public catalog, and OpenAPI document over HTTPS, with a 10-second
transfer deadline, a 1 MiB response cap, and no redirect following. It checks
HTTP 200, the expected media type, and a content marker or JSON contract.
The default slow-response threshold is three seconds, including connection
setup and body transfer. Slow successful responses and unavailable responses
both fail the run; they remain distinguishable in the JSON measurements.
Every configured endpoint is sampled even when another fails.

The public API is separately deployed. Once it has a public HTTPS origin,
set the repository Actions variable `PUBLIC_API_ORIGIN` to that origin
(no path, credentials, or query). The same workflow will probe its
`/api/v1` discovery endpoint. Without this variable the report explicitly
records that the API is not configured; the static host is not an API
availability check.

Run manually from the repository root with Python 3.10+ and curl:

```sh
python3 tools/public/monitor.py
python3 tools/public/monitor.py --api-origin https://archive.example --slow-seconds 3
```

Replace the example origin with the actual public API origin. When running
the monitor on a persistent host with a local sendmail-compatible relay, set
`ARCHIVE_ADMIN_NOTIFICATION_EMAIL` to the authorized mailbox; the optional
`--recipient` argument overrides it. The shared notification helper sends
one email for each newly observed unavailable or slow endpoint and rearms it
after the condition clears. See the
[administrator notification runbook](../administrator/notifications.md) for
relay setup, private deduplication state, and delivery testing.

The script requires no tokens, storage access, or admin endpoints. The hosted
workflow retains JSON measurements for 30 days, including failing runs, and
exposes failures through GitHub Actions. Enable GitHub Actions failure
notifications for the responsible operator; ephemeral hosted runners do not
have the persistent host's local mail relay. Use the retained samples to
investigate changes in latency. Scheduled Actions runs can be delayed or
skipped, and a single runner measures only its own network path. These checks
are not continuous uptime measurement, a database health check, a
percentile-based SLA, or consensus verification. Production promotions are
checked separately by the [production deployment smoke workflow](deployment-smoke.md),
which probes the exact Vercel deployment after it has been promoted to
production traffic.
