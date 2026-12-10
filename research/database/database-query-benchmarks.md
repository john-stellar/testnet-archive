# PostgreSQL query performance benchmarks

Run the benchmark only against a disposable PostgreSQL database with a role
allowed to create schemas. Configure libpq through the environment or a
local credential provider; do not put credentials in command lines or Git.

```sh
python -m pip install -r requirements-postgres.txt
python tools/database/database_benchmark.py --synthetic --rows 10000 --repeats 20 > query-benchmarks.json
```

The runner applies the real archive migrations in a uniquely named scratch
schema, generates two reset histories with overlapping ledger sequences and
transaction hashes, populates representative indexed tables, analyzes table
statistics, and drops its schema on exit (including ordinary failures).
The payload bytes are synthetic SQL fixtures, not verified Stellar XDR.
Never point this workload at a production database: it uses DDL, storage,
and the migration advisory lock. An interrupted process may leave its own
scratch schema, which an operator can inspect and remove separately.

The workload measures seven reads: reset-qualified ledger point and close-time
range, transaction hash joined to result across resets, account, asset, and
contract transaction histories, and contract event history. Histories return
at most 50 rows in deterministic descending position order. Each sample
must return the exact expected rows; incorrect or empty-by-accident results
fail rather than appearing fast. Seed generation is not timed.

One warmup precedes 20 complete fetches by default. JSON records raw
client elapsed milliseconds (including round trip, decoding, and result
checking), median, nearest-rank p95, PostgreSQL version, migration version,
fixture size, repeat count, and an independent EXPLAIN (ANALYZE, BUFFERS,
FORMAT JSON) for each query. The plan captures server execution/planning
time, actual rows, and buffer activity. These are warm, single-client,
synthetic measurements, not cold-cache or production throughput estimates.

The dedicated CI workflow runs correctness and cleanup tests and uploads
the default 20,000-ledger baseline as `query-benchmarks.json`. Compare
artifacts on the same PostgreSQL version, fixture size, and similar runner
hardware. Review p50/p95, buffer reads, actual rows, and scan/sort changes;
repeat suspicious measurements before attributing a regression. CI does
not enforce arbitrary millisecond cutoffs on shared runners. A 120-second
statement timeout and a ten-minute CI job timeout bound runaway queries.
Use larger fixture sizes (up to 1,000,000 ledgers per reset) in a suitably
sized disposable environment for scale experiments.

This establishes a repeatable baseline, not a production latency SLO or
concurrency/load test. No database schema or runtime queries are changed.
