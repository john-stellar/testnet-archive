# Administrator import workflow

Use this runbook to plan, queue, monitor, and verify a historical Testnet
import. Collection, database ingestion, and public publication are separate
stages; a completed collection job is not proof of either of the latter.

## 1. Check readiness

- Use the operator-provided HTTPS administrator origin, not the anonymous
  explorer. Authenticate with an authorized administrator client and confirm
  access to `GET /admin/whoami` and `GET /admin/imports`. Follow the
  [authentication](../administrator/authentication.md),
  [authorization](../admin/authorization.md), and [CSRF](../admin/csrf.md)
  requirements. Never place credentials in URLs, job JSON, or incident records.
- Confirm the administrator service reads the latest completed source inventory
  and the worker and administrator service share the same private persistent
  job database. See [job controls and worker deployment](jobs.md).
- Check worker health, queue backlog, free space, resource ceilings, and
  configured [size](size-limits.md) and [budget](budget-limits.md) limits.
  Review existing jobs before submitting overlapping work. If inventory is
  unavailable or stale, have the operator refresh it through the
  [discovery service](../datalake-discovery-service.md); an unavailable
  catalog is not an empty catalog.

## 2. Select and review

Open the import dashboard. Select a discovered reset and inclusive first
and last ledger sequences, then choose Add range. Add or remove ranges
as necessary; ledger numbers in different resets identify different records.
See [range selection](range-selection.md) and [coverage states](selection-coverage.md).

For discovery by exact compressed object, use the
[individual batch picker](batch-selection.md). For approximate UTC dates,
use the dashboard's time-range preview; objects without matching close-time
metadata are unknown, and matches are candidates rather than a complete
time interval. These two pickers are read-only planning aids: the current
job submission contract accepts reset-qualified ledger ranges, not raw
object keys or timestamps. Translate reviewed candidates into ranges,
then compare the actual resolved object set; do not submit if it differs
from the intended scope.

Review the resolved scan ID, normalized ranges, unique compressed objects,
whole-batch expansion, uncovered ranges, and gross compressed bytes.
Even a single ledger may require an entire compressed object. Distinguish
already imported, source-listed but not imported, unavailable, and unknown
coverage. Estimates are not actual database size or cloud charges; retained
objects can still count toward gross limits. Narrow an oversized or
over-budget selection rather than bypassing limits. An uncovered or stale
selection is not approval to import missing data.

## 3. Queue the reviewed selection

The dashboard's confirmation summary is a read-only review, not a submit
button. Use the protected job API documented in [job controls](jobs.md).
Resolve the final selection with `GET /admin/imports/resolve`, passing
the URL-encoded JSON ranges in the `ranges` query parameter. Review its
current response before issuing `POST /admin/imports/jobs` with JSON
containing only the confirmed scan ID and ranges, for example:

```json
{
  "scan_id": 2,
  "ranges": [
    {"reset_date": "2025-06-18", "first_ledger": 5, "last_ledger": 10}
  ]
}
```

The values are synthetic examples from the dashboard integration test,
not claims about a live inventory. Use the actual returned scan ID and
ranges. Send JSON through the configured authorized client; browser
mutations require the trusted origin and CSRF header. The server resolves
the plan again, applies current limits, and stores the exact ordered
source objects. A successful submission returns HTTP 201 and a queued
job ID; it does not start a worker.

Record the job ID, scan ID, reset-qualified ranges, reviewed object count,
compressed bytes, and submission time privately. If the response is lost,
inspect the existing queue and history before retrying to avoid duplicate
jobs. A 401 or 403 requires resolving authentication or authorization
rather than retrying with weaker protections; a 409 requires a fresh
scan/selection review, and a 413 or 422 requires reviewing size, coverage,
or budget rejection. A service failure is not a successful submission.

## 4. Monitor and control collection

Reload the dashboard or read `GET /admin/imports/jobs/ID` using the
returned ID. The checkpoint counts completed whole objects, not
transactions or database rows. Compare remaining objects and progress
age with the independent [import alerts](alerts.md), worker heartbeat,
and private logs. The bulk collector's progress and history are separate
from queued-job progress.

Use the protected POST job-control endpoints `/pause`, `/resume`, and
`/cancel` beneath the job URL. Pause and cancellation are cooperative;
an active object can finish first. Resume preserves the checkpoint.
Failed and canceled jobs are terminal; after investigating, submit a
fresh reviewed selection if appropriate. Neither cancel nor pause deletes
retained data. Inspect the dashboard's failed-batch queue and
[history](job-history.md) to identify the failed object and prior attempts.

If the worker stops unexpectedly, follow [lease and restart recovery](jobs.md).
Do not reset cursors manually or remove collector reservations while writers
are active. For abandoned staging, follow the
[staging recovery procedure](../abandoned-staging-recovery.md).
For conflicting bytes or record identities, stop affected work and follow
[historical conflict resolution](../administrator/conflict-resolution.md);
never overwrite canonical history to make a retry succeed.

## 5. Verify, ingest, and publish

Once the job completes, reconcile its planned objects against retained
immutable artifacts and manifests. Run the archive audit with decoded
sequence verification, retain independent artifact and manifest pins,
and compare prior pins against the expanded archive using
[independent digest verification](../independent-archive-digests.md).
Record any gaps and verification limitations. Do not equate a successful
job, matching sizes, or sequence checks with consensus authenticity.

The queued collection worker retains compressed source objects; the
operator must separately ingest verified artifacts and manifests into
PostgreSQL using [transactional ingestion](../transactional-ingestion.md).
Require successful batch transactions and reconcile reset-qualified
identities, ledger counts, and storage references using
[archive reconciliation](../archive/reconciliation.md). Retry a transient
database failure at the whole-batch boundary; investigate conflicts.

Export committed-database coverage and imported statistics from successful
transactions as described in the ingestion runbook. Use the normal
[archive operations](../archive/operations.md) and
[public deployment smoke checks](../public/deployment-smoke.md) to publish
and verify the appropriate snapshots and permanent references. Preserve
the previous verified publication when an audit or export fails; do not
advertise source-listed or merely downloaded objects as committed database
coverage. Keep quarantine evidence, private queue data, and credentials
out of the public deployment.

Close the operator record only after documenting the final job state,
actual retained and committed scope, verification results, publication
status, and any unresolved gaps or follow-up. A collection-only operation
may end with verified retained artifacts, but explicitly record ingestion
and publication as outstanding.

## Acceptance checks

The existing [dashboard integration tests](../../tests/admin/test_dashboard_integration.py)
exercise authenticated navigation, range resolution, read-only previews,
stale scans, budget and size rejection, CSRF, job creation and control,
and audit records against isolated synthetic inventory. Run
`python -m unittest tests.admin.test_dashboard_integration -v` in the
repository's configured development environment; the Archive integrity
workflow also discovers the suite. The operational checks above are not
a claim that a production worker, database, or hosting environment has
been provisioned or exercised.
