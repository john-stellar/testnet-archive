# Import budget limits

The authenticated range-resolution preflight supports two independent operator
budget limits. Configure either pair (or both) in the administrator service's
runtime environment, using nonnegative decimal values and whole cents for limits:

| Limit (USD) | Cost assumption (USD per decimal compressed GB) |
| --- | --- |
| `TESTNET_ARCHIVE_IMPORT_MONTHLY_STORAGE_BUDGET_USD` | `TESTNET_ARCHIVE_IMPORT_MONTHLY_STORAGE_USD_PER_COMPRESSED_GB` |
| `TESTNET_ARCHIVE_IMPORT_PROCESSING_BUDGET_USD` | `TESTNET_ARCHIVE_IMPORT_PROCESSING_USD_PER_COMPRESSED_GB` |

An unset pair disables that particular budget, while zero is an actual zero-dollar
cap. Partial or malformed configuration fails application startup. No request
parameter can override the configured limits. Restart the service after editing
its configuration. Use operator-calibrated effective rates for the chosen storage
and processing deployment: incorporate database expansion, copies, and compute
throughput in the rates where relevant (see [database cost scenarios](../database/database-cost-estimate.md)).
There is no default assumed provider or workload.

The server sums gross compressed bytes of the deduplicated whole-batch plan,
divides by 1,000,000,000, and multiplies by each configured rate. The monthly
storage cost assumes constant capacity; processing is a one-time cost. Exact
rational arithmetic compares costs with caps before display rounding (upward to
cents). Equality passes. An exceeded cap or uncovered requested history returns
HTTP 422 with the budget assessment and a readable reason rather than an accepted
plan. Missing inventory remains unavailable. Retained objects are conservatively
counted in gross budget calculations, even if a separate incremental estimate
excludes them. A passing result includes the assessment alongside the plan.
The existing dashboard displays rejected preflight reasons.

These are configurable planning limits, not cloud billing controls. The proxy
rates are not measured decoded sizes or actual cost quotes; include overhead
and a safety margin. The administrator service has no job submission or import
execution route yet. A future executor must re-resolve and check the same policy
against the current selection before dispatch, and enforce runtime resource and
spending controls independently. The preview does not provision, download, or
write archive data.
