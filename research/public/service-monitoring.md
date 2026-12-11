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
(no path, credentials, or query). The same workflow probes the API discovery,
liveness, and readiness endpoints: `/api/v1`, `/api/v1/health/live`, and
`/api/v1/health/ready`. The JSON report includes each endpoint's HTTP status
and response time, plus the synthetic API probe count, failed-probe count,
error rate, and p50, p95, and maximum latency in milliseconds. The default
maximum API error rate is zero; use `--max-api-error-rate` with a value from
zero to one to allow a measured fraction of failed probes. Slow API probes
still fail the run. When the variable is absent, the report explicitly marks
the API as unconfigured and reports a null error rate rather than inventing
measurements. The static host is not an API availability check.

The synthetic error rate is failed API probes divided by API probes in that
workflow run. It is not a request-volume-weighted production traffic rate or
an SLA. For actual requests, the shared public HTTP handler emits one
sanitized INFO log event after processing each request, with numeric `status`,
`latency_ms`, and a `completed` flag. It deliberately omits methods, paths,
query strings, headers, peer addresses, and response bodies. A deployment log
collector can aggregate `status >= 400` as the HTTP error rate, `status >= 500`
as the server-error rate, and latency percentiles from `latency_ms`; count
`completed=false` as failed even if a response status was already sent. The
shared server enables INFO logging by default when the process has no logging
configuration; deployments with their own handlers must retain INFO events
from `archive.public_http`. No in-process counters, public metrics endpoint,
or production log aggregation service is provisioned by this repository.

Run manually from the repository root with Python 3.10+ and curl:

```sh
python3 tools/public/monitor.py
python3 tools/public/monitor.py --api-origin https://archive.example --slow-seconds 3
python3 tools/public/monitor.py --api-origin https://archive.example --max-api-error-rate 0.05
```

Replace the example origin with the actual public API origin. When running
the monitor on a persistent host with a local sendmail-compatible relay, set
`ARCHIVE_ADMIN_NOTIFICATION_EMAIL` to the authorized mailbox; the optional
`--recipient` argument overrides it. The shared notification helper sends
one email for each newly observed unavailable or slow endpoint and rearms it
after the condition clears. See the
[administrator notification runbook](../administrator/notifications.md) for
relay setup, private deduplication state, and delivery testing.

The script
requires no tokens, storage access, or admin endpoints. The workflow retains
JSON measurements for 30 days, including failing runs, and exposes failures
through GitHub Actions; enable workflow-failure notifications for operators.
Scheduled Actions runs can be delayed or skipped, and a single runner measures
only its own network path. These checks are not continuous uptime measurement,
a database health check, a percentile-based SLA, or consensus verification.
Production promotions are checked separately by the [production deployment
smoke workflow](deployment-smoke.md), which probes the exact Vercel deployment
after it has been promoted to production traffic.
