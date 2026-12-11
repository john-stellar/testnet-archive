# Network transfer and operating-cost monitoring

The read-only operating-cost monitor combines two deliberately separate data
sources:

1. Durable per-claim import-worker measurements from the persistent SQLite
   queue, including response-payload bytes and CPU time.
2. A normalized usage snapshot exported by the operator from provider billing
   and usage dashboards. This can include ingress, egress, and actual service
   charges across object storage, hosting, compute, databases, and monitoring.

The monitor does not call provider APIs, read credentials, access billing
accounts, or provision infrastructure. Keep provider exports and generated
reports outside Git in an access-controlled directory.

## Import-worker measurements

Every worker claim stores a replaceable snapshot in
import_job_metrics_history, keyed by its random claim identifier. The
existing import_job_metrics table continues to expose the latest job
snapshot. The monitor reads the history table in read-only mode and attributes
a claim to the period containing its last recorded checkpoint.

Run for a UTC billing period:

~~~sh
python tools/storage/operating_costs.py \
  --database /path/to/import-jobs.sqlite \
  --period-start 2026-12-01T00:00:00Z \
  --period-end 2027-01-01T00:00:00Z \
  --worker-transfer-usd-per-unit 0.01 \
  --worker-compute-usd-per-hour 0.60 \
  --unit GB
~~~

The worker transfer measurement counts response-body payload bytes, including
retries. It excludes HTTP headers, TLS, transport overhead, public downloads,
and unrelated host traffic. Collector CPU is available only when every
bounded child process returns a valid measurement; coordinator thread CPU is
reported separately. Worker cost estimates use only those measurements and
operator-supplied rates. They exclude idle host capacity, PostgreSQL, API and
frontend compute, object-storage requests, public egress, tax, and provider
minimums. A missing claim-history table or incomplete measurement is unknown,
not zero.

A claim spanning a billing-period boundary is assigned to the period of its
last recorded checkpoint. A hard host or process failure can leave only the
last checkpointed snapshot. Reconcile measured worker payload with the
provider's own network counters; the two measure different layers.

## Provider usage snapshot

Export the provider's usage and billed charges for the exact billing period,
then normalize them to this schema. Use one row per provider/service pair,
including every cost center needed for a complete total:

~~~json
{
  "schema": "stellar-testnet-provider-usage-v1",
  "currency": "USD",
  "observed_at_utc": "2026-12-11T12:00:00Z",
  "period_start_utc": "2026-12-01T00:00:00Z",
  "period_end_utc": "2027-01-01T00:00:00Z",
  "services": [
    {
      "provider": "Cloudflare",
      "service": "R2",
      "network_in_bytes": 1000000,
      "network_out_bytes": 2000000,
      "cost_usd": "1.23"
    },
    {
      "provider": "Example",
      "service": "Compute",
      "network_in_bytes": null,
      "network_out_bytes": null,
      "cost_usd": "12.50"
    }
  ]
}
~~~

Each service must contain all five fields. Use a nonnegative integer for
reported byte counts, or null when the provider does not report that
direction. Use zero only when the provider confirms zero usage. cost_usd is
an exact nonnegative decimal string for that service's total billed cost, or
null when unavailable. Do not include account identifiers, customer data,
credentials, signed URLs, or invoice attachments.

If any service has an unknown cost, the complete reported spend is unknown;
the monitor still reports the known subtotal separately. The same rule applies
to aggregate ingress and egress. Do not omit a service to make the total look
smaller. Currency must be USD, and duplicate provider/service rows are
rejected.

## Budget and transfer alerts

Use the provider snapshot with explicit limits:

~~~sh
python tools/storage/operating_costs.py \
  --database /path/to/import-jobs.sqlite \
  --provider-report /etc/testnet-archive/provider-usage.json \
  --budget-usd 250.00 \
  --max-network-egress-bytes 1000000000000 \
  --warning-percent 80 \
  --worker-transfer-usd-per-unit 0.01 \
  --worker-compute-usd-per-hour 0.60 \
  --unit GB
~~~

The period is taken from the provider snapshot. The command reports actual
provider spend and network ingress/egress separately from worker estimates.
Warnings begin at the configured percentage (80% by default); critical
alerts begin at 100%. Exit status is 0 when configured thresholds are below
warning, 1 when one or more thresholds are reached, and 2 when inputs or
measurements cannot be read or validated. A threshold whose source data is
unknown remains unknown and does not silently pass as zero.

Schedule the command on the persistent operator host after the provider
export is refreshed, and route nonzero exit status and missing scheduled runs
to the monitored operator alert destination. Exit status 2 means a
configured threshold could not be evaluated, or the configured worker
database has no claim-history table; restore the data source before treating
the report as healthy. Keep provider-native billing alerts enabled as well:
notifications can be delayed, and neither this monitor nor an application
quota is a hard provider spending cap. Reconcile actual invoices monthly and
update provider exports, budgets, and unit rates when billing terms change.

Provider-reported actual costs and worker estimates must not be added when
the provider bill already includes those worker transfers or compute charges.
The monitor does not calculate storage-only quotas; retain the separate
[storage capacity and billing alerts](storage/quotas.md) for object inventory.
