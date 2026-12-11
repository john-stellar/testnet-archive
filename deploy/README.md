# Infrastructure and service boundaries

This is the deployment map for the Testnet archive. It describes the
components in this repository and the intended production separation, not
an assertion that every service or storage provider has been provisioned.
The current Vercel explorer publishes the static interface and supports the
separate permanent-download gateway; it is not the catalog API, an import
worker, or a persistent archive host.

## Service ownership and deployment

| Component | Repository entry point / runbook | Responsibility and state | Exposure |
| --- | --- | --- | --- |
| Static explorer | [web/](../web/), [Vercel configuration](../vercel.json) | HTML, JavaScript, public snapshots, and local browser verification; no private runtime state | Anonymous HTTPS |
| Permanent download gateway | [api/download.py](../api/download.py), [redirect contract](../research/permanent/download-redirects.md) | Resolve exact approved reset/key pairs to a separate public release origin; no private bucket or upstream fallback | Anonymous HTTPS |
| Public catalog API | [tools/source-inventory-api.py](../tools/source-inventory-api.py), [REST contract](../research/public/rest-api.md) | Read-only SQLite source catalog and configured PostgreSQL public indexes; bounded GET/HEAD queries and published evidence | Separate HTTPS ingress; upstream listener restricted |
| Administrator API | [tools/admin/auth.py](../tools/admin/auth.py), [authentication](../research/administrator/authentication.md) | Authorize and audit administrative requests; resolve and queue imports; own private session and audit state | Separate protected HTTPS ingress, exact /admin namespace |
| Import worker | [tools/imports/job-worker.py](../tools/imports/job-worker.py), [job controls](../research/imports/jobs.md) | Consume authorized jobs from a persistent SQLite queue; collect and verify batches with resumable whole-object checkpoints | Private persistent host; no public job submission |
| Discovery, collection, and audit | [systemd units](systemd/README.md), [reset collection](../tools/reset/collection.py) | Observe upstream listings, retain reset-qualified exports, and check retained bytes; separate scheduled jobs | Private persistent host; public upstream is a read-only input |
| Publication and download origin | [publication permissions](../research/storage/permissions.md), [origin runbook](public-origin/README.md) | Trusted publisher approves and releases independently checked bytes and public snapshots; origin reads only published releases | Dedicated anonymous read-only HTTPS origin when enabled |
| PostgreSQL and migrations | [migrations/postgresql/](../migrations/postgresql/), [role model](../research/postgres/roles.md) | Persist hosted indexes and private ingestion/control metadata; schema changes belong to a separate migration identity | Private database connections only |

The directory names describe the current source layout, not a requirement
that these workloads share a process, host, account, or deployment.
The current worker queue is SQLite; the hosted PostgreSQL control schema
does not by itself migrate that queue. The local database Compose setup
is for development and testing only.

## Data flow and authority

- Public source listing and collection jobs read upstream Galexie data.
  Discovery updates the source inventory; it does not establish that
  listed history has been imported, retained, published, or verified.
- An administrator submits an authorized import selection to the queue.
  The worker consumes it asynchronously on a persistent host. An HTTP
  request does not start a worker or grant the public API write access.
  Keep the administrator and worker pointed at the same trusted queue,
  with no public access to the queue or its directory.
- Collectors and ingestion workers retain original compressed bytes and
  provenance manifests in reset-qualified, non-replacing storage. Database
  indexes and coverage observations describe these records but cannot replace
  the original archive bytes or independent digest pins.
- A separate publisher reads approved retained objects, checks size and
  independently pinned SHA-256, publishes without overwriting an existing
  identity, and only then exposes the corresponding public catalog or
  snapshot. Failed publication must not replace the last valid snapshot.
  The static explorer, public API, and redirect gateway consume published
  state; they do not authorize imports or make private storage public.
- Anonymous downloads go through a verified public delivery path or the
  permanent redirect to the dedicated release origin. A missing or
  unavailable published record must not trigger a private lookup,
  an import, or an upstream redirect.

Keep reset identity, source observations, imported coverage, published
availability, and consensus verification distinct throughout this flow.

## Trust, persistence, and failure boundaries

Follow [public and administrative service isolation](../research/public/service-isolation.md)
for separate process identities, ingress routing, and header handling.
Use the public service's read-only database role, restrict ingestion and
administration to their intended roles, and run migrations as a dedicated
owner only during controlled deployment. Do not put administrator credentials,
job queues, audit/session data, private manifests, or write-capable storage
credentials in the public service or web root. The publisher is a separate
identity; the origin and download gateway never need private ingestion
credentials. Keep runtime secrets outside the repository and inject only
the configuration needed by each workload.

Archive bytes, independent pins, private catalogs, the import queue, and
audit records require persistent storage. Back up and restore each according
to its own recovery requirements; a PostgreSQL dump does not include the
raw archive or separate SQLite state. Keep private backups outside public
release directories. See [archive recovery](../research/backup-recovery.md)
and [database backups](../research/database/backups.md).

Use distinct development, testing, and production resources and identities.
The [local PostgreSQL environments](postgres/README.md) and
[storage environment isolation](../research/storage/environments.md) describe
the existing separation mechanisms. GitHub Actions runs tests and monitoring
on ephemeral runners; it is not the persistent collection or backup host.

Monitor the explorer, catalog API, retained-download origin, worker,
and scheduled collection independently. The catalog liveness and readiness
probes cover different conditions; neither proves historical completeness.
Use [public service monitoring](../research/public/service-monitoring.md)
and [worker heartbeats](../research/worker-heartbeats.md) alongside
storage capacity, queue progress, backup freshness, and verification alerts.
A component outage must not be reported as an empty archive or trigger
unauthorized writes. Deployments, ingress restrictions, provider permissions,
and restore readiness still require operator verification before production use.

## Release ordering

Use the same reviewed commit for the database migrations, API, persistent worker,
and static frontend. A successful build or Git merge does not authorize
production promotion. Stage and verify the exact revision in an isolated
staging environment first.

### Coordinated release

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

### Compatibility and recovery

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

### Hosting boundaries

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
