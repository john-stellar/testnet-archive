# Production and staging environments

Production serves the public archive and retains authoritative imported history.
Staging rehearses the same reviewed release using independent infrastructure and
disposable or explicitly approved public fixtures. Both use Stellar Testnet
source data; neither environment changes the Stellar network.

| Boundary | Production | Staging |
| --- | --- | --- |
| Static frontend | Existing Vercel production project and domain | Separate Vercel project and access-restricted staging domain |
| Public and administrator APIs | Separate production upstreams and service identities | Separate staging upstreams and service identities |
| PostgreSQL | Dedicated cluster and database, production-only migration and runtime roles | Dedicated cluster and database, staging-only migration and runtime roles |
| Persistent worker and collector | Dedicated production OS account, state directory, queues, and archive volume | Dedicated staging OS account, state directory, queues, and archive volume |
| Object storage | Production bucket and fixed `production/` prefix | Staging bucket and fixed `staging/` prefix |
| Public release origin | Production-only release root and hostname | Separate staging release root and hostname |
| Backups and monitoring | Production-only backup destination and alerts | Separate staging backup destination and alerts |

Provision separate resources and credential scopes at the provider; different
names alone do not prevent cross-environment access. Do not point staging at
production databases, queues, private archives, buckets, release roots, or
administrator services, even for read-only testing. Keep service credentials
outside Git and use distinct workload identities. Local development and
disposable testing remain independent of both hosted environments.

## Configure each deployment

- Keep the existing production Vercel project and domain intact. Configure a
  separate staging project with the same `web/` root and reviewed source
  revision. Restrict staging access and publish only staging snapshots. Never
  promote a staging hostname or generated staging data to production.
- Follow [service isolation](../research/public/service-isolation.md) separately
  on each deployment. Do not route staging requests to production upstreams.
- Provision the two PostgreSQL clusters and separate migration and runtime roles
  before applying the [same migrations](../research/database/migrations.md).
  Confirm the server and database identity using the intended connection before
  running migrations. Never use production backups as staging fixtures.
- Install the [persistent units](systemd/README.md) under different dedicated
  OS accounts, preferably on separate hosts. Each checkout, user state directory,
  queue, lock file, archive volume, and backup destination must be independent.
  The existing default state paths are relative to the service account; do not
  share the same account or mount either environment's state in the other.
- Set the explicit environment and bucket using
  [storage configuration](../research/storage/environments.md). Grant each
  environment's identities access only to its own bucket and prefix.
- Use separate [artifact origins](public-origin/README.md), release filesystems,
  access policies, and monitoring observations.

## Release and acceptance

1. Deploy the reviewed revision to staging, migrate its database, and exercise
   discovery, import, read-only queries, and artifact delivery using small
   approved fixtures. Confirm the environment's identities and endpoints.
2. Verify at the providers that staging identities cannot access production
   database, object, backup, or administrative resources, and vice versa.
   Use disposable probes in the intended environment; never attempt a
   destructive operation against retained production history.
3. After staging and CI pass, deploy the same reviewed code revision to
   production with the production configuration. Do not copy staging state or
   credentials. Use the existing migration and backup procedures and check
   production health independently.
4. Record the deployed revision and acceptance results for each environment.
   If verification fails, stop promotion and investigate. Roll back application
   code only when compatible with the applied database schema; otherwise use a
   reviewed forward migration.

The storage tests exercise explicit selection and fail-closed bucket isolation
with synthetic SDK requests in the existing Archive integrity CI matrix.
These repository configurations and procedures do not create hosted resources,
change the live deployment, or verify provider permissions. Operators must
complete the provisioning and acceptance checks before enabling either hosted
writer.
