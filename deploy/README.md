# Release ordering

Use the same reviewed commit for the database migrations, API, persistent worker,
and static frontend. A successful build or Git merge does not authorize
production promotion. Stage and verify the exact revision in an isolated
staging environment first.

## Coordinated release

Run [release-order.py](release-order.py) on the trusted Linux deployment
controller, using a stable, protected lock file per environment and a trusted
operator-supplied executable adapter:

```sh
python deploy/release-order.py --environment staging \
  --revision "$RELEASE_SHA" --adapter /opt/archive/release-adapter \
  --lock /var/lock/archive/staging-release.lock
```

The SHA must be the full reviewed Git commit. The adapter receives exactly
three positional arguments: environment, revision, and stage. It must wait
for each operation and its checks to finish, return nonzero on failure, use
bounded operation timeouts, and not background deployment operations. Bind
all artifacts and checks to that revision and the designated environment,
not a moving branch or the most recent deployment.

| Stage | Required completion condition |
| --- | --- |
| preflight | Verify release artifacts, target isolation, credentials via approved runtime identities, staging evidence for production, backward compatibility, recovery plan, and exclusive deployment ownership. Prevent independent production frontend promotion. |
| drain-writers | Stop accepting new import jobs, drain or checkpoint running jobs, stop conflicting scheduled writers and administrator writes, and confirm no incompatible writers remain. |
| backup | Create and verify a recoverable database backup and preserve the last known-good release references and archive state. |
| migrate | Run the [checksummed PostgreSQL migration runner](../research/database/migrations.md) with the migration identity against the intended database; require successful completion. |
| deploy-api | Deploy the API revision with its restricted runtime identity; keep older supported clients compatible. |
| verify-api | Check readiness, representative read-only endpoints, schema compatibility, and stable historical references on the actual candidate. |
| deploy-worker | Start the matching worker with its persistent queue and storage, initially without admitting new work if verification requires it. |
| verify-worker | Verify process readiness, heartbeat and queue checkpoint recovery, then resume authorized writers and scheduling. |
| promote-frontend | Promote the already-built and verified frontend revision only after API and worker checks succeed. |
| verify-frontend | Verify the actual published revision, assets, API connectivity, and representative permanent URLs. |

The coordinator stops on the first failing stage. It holds a nonblocking
exclusive local lock during execution and does not automatically retry or roll
back. The adapter must be idempotent where practical and keep an external
release record. A controller crash or interrupted adapter may leave an
operation in progress: inspect the actual component state before restarting.
The local lock does not protect multiple controllers, so use a single
controller or an external environment-wide deployment lease encompassing all
other deployment paths.

## Compatibility and recovery

Use expand/contract migrations: add backward-compatible schema first, deploy
compatible consumers and writers, and defer destructive changes to a
separately reviewed release after all older consumers are retired. Do not
rewrite applied SQL or run migrations concurrently with incompatible writers.
See the [public API compatibility policy](../research/public/api-compatibility.md).

On failure, leave later stages unexecuted. Preserve existing archived objects,
job checkpoints, and published identifiers. Reconcile the failed stage before
resuming; only redeploy an older application revision when its schema and
queue compatibility are verified. Prefer a forward database fix over
destructive down migrations or restoration that would discard accepted data.
Keep the public frontend compatible with the old and new API during transition.

## Hosting boundaries

The existing [systemd units](systemd/README.md), PostgreSQL migration runner,
and Vercel static frontend remain independent deployment targets. The
coordinator is an ordering contract, not a provisioned production adapter.
Configure the actual host-specific commands, readiness checks, and external
deployment lease outside this repository. If the Vercel project auto-promotes
production builds from main, configure manual or gated production promotion
before using this procedure for a cross-component release; previews may build
independently. Do not run a persistent ingestion worker on Vercel.

The Archive integrity Python matrix discovers the release-order tests. They
use a synthetic executable adapter and local files; no live deployment,
production database, or credentials are required.
