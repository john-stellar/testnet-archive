# Maximum import sizes

The administrator range resolver enforces server-owned per-plan ceilings
before returning a resolved import plan. Configure the administrator service
environment and restart it to change them:

| Environment variable | Default | Meaning |
| --- | ---: | --- |
| `TESTNET_ARCHIVE_MAX_IMPORT_OBJECTS` | 2000 | Distinct reset-qualified source objects |
| `TESTNET_ARCHIVE_MAX_IMPORT_COMPRESSED_BYTES` | 107374182400 (100 GiB) | Sum of full listed compressed object sizes |
| `TESTNET_ARCHIVE_MAX_IMPORT_LEDGER_RECORDS` | 2000000 | Sum of inclusive whole-batch ledger counts |

Use positive decimal integers. The object limit can be lowered, but cannot
exceed the existing 2000-object response safety ceiling. The other two
limits can be set up to 2^63 − 1. Invalid configuration fails application
startup; there is no implicit unlimited mode. Values exactly at the
ceiling are accepted. Defaults are conservative planning limits, not
measured host capacity.

The resolver counts each reset-qualified object key once, even when
multiple disjoint draft ranges intersect it. Distinct overlapping source
objects count separately because processing them may repeat work. A
single selected ledger can incur the entire batch's compressed bytes
and record count. The limits apply cumulatively across all selected
resets, including already retained objects; missing intervals are not
invented or counted as known workload. The accepted plan includes
`import_size_limits` with configured limits and observed totals. An
oversized selection returns HTTP 413 with an actionable error and no
partial plan. Existing query and range-count restrictions remain.

This is a read-only preflight guard, not a claim about decompressed bytes,
database size, actual source payloads, or disk availability. No import job
execution endpoint currently exists. Future job creation and execution
must re-resolve the selection and apply the same `ImportLimits` at the
trusted boundary, pin the inventory, and enforce actual byte/record
limits during processing. Neither the local draft nor the single-range
boundary preview authorizes work. Independently enforce per-object
compressed and decoded byte caps and disk capacity in the collector.
