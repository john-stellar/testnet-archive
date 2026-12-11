# Public query load baseline

Run the fixed public HTTP workload from the repository root, using the
same base dependencies as the public REST API tests:

```sh
python -m unittest tests.public.test_query_load -v
```

The test starts the real read-only API handlers on ephemeral loopback ports
with disposable SQLite catalogs and a synthetic coverage snapshot. It seeds
160 source objects across two reset histories and checks discovery, filtered
inventory, cursor continuation, CSV export, reset listing, and reset-qualified
coverage. It verifies known fixture results before measuring, compares every
measured response with the validated baseline, and confirms that all catalog
and snapshot bytes are unchanged afterward.

The fixed workload executes five samples of each of the six reads with one
worker and then four workers (30 requests per phase). It records elapsed
phase time and sorted per-endpoint samples, median, and nearest-rank p95 in
milliseconds. Individual measurements include the local HTTP round trip,
body parsing, and correctness assertions. With five samples, p95 is the
maximum observed value, not a reliable estimate of a population percentile.
Fixture creation and warmup are excluded. Incorrect responses, transport
failures, and storage changes fail the test. Timing is descriptive rather
than a fixed CI cutoff because shared runner performance varies.

The Public query load baseline workflow retains the JSON output for 30 days.
Compare repeated runs on similar runner hardware and fixture versions.
The fixed test has no remote target or adjustable load settings and never
queries a deployed service. It complements the
[PostgreSQL query benchmarks](../database/query-benchmarks.md), which measure
indexed SQL queries on synthetic histories, and the
[availability monitor](service-monitoring.md), which probes the deployed
static site. This baseline does not measure production capacity, the
PostgreSQL-backed HTTP routes, sustained throughput, CDN behavior, or a
production SLA. Those require a separately provisioned, representative
staging environment and operator-approved performance evaluation.
