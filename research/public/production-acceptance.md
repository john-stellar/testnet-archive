# CI and production smoke acceptance

Use this gate for a release candidate, not as a substitute for the
[coordinated release procedure](../../deploy/README.md#release-ordering).
Record the exact revision and links to the observed CI and production
runs in the release evidence. A pending, missing, cancelled, or failed
required check does not satisfy acceptance.

## Before merging

1. Identify the full candidate PR head SHA. Inspect the required status
   checks configured for the target branch and the applicable workflows
   for that revision. Review the actual job conclusions, not just the
   combined legacy commit status or a successful preview build.
2. Require successful completion of the applicable
   [Archive integrity matrix](../../.github/workflows/archive-integrity.yml),
   browser, database, storage, dependency, and other required jobs.
   A conditional job may be skipped only when it is not applicable; record
   the reason. Do not disable a check, change its required status, or use
   a successful result from an earlier revision to approve a new head.
3. Run the [Production deployment smoke](../../.github/workflows/production-deployment-smoke.yml)
   and [Public interface smoke](../../.github/workflows/public-interface.yml)
   workflows. Changes to this acceptance guide trigger both workflows on
   pull requests and pushes to main. Review both origin-specific jobs,
   including the static asset checks and published permanent URL browser
   checks. The alias probes during PR CI verify the currently served
   production sites, not the candidate or its preview.
4. Record the PR URL, head SHA, check run URLs and conclusions, any
   justified skips, and the UTC observation time. If the head changes,
   repeat the candidate CI verification before merging.

## After promotion

Check the deployment provider's production assignment and Git metadata
against the intended release SHA. A successful deployment or a working
alias alone does not identify the revision being served. Use the
[promotion smoke workflow](deployment-smoke.md) triggered by the Vercel
promotion event, and confirm its deployed SHA and job conclusion. If no
promotion run is available, use the documented manual check and retain
separate deployment metadata establishing the production assignment.

Run the following credential-free probes against both public origins
from the reviewed revision, or use the corresponding workflow runs:

```sh
python3 -m tools.public.deployment_smoke https://testnet.wooten.link
python3 -m tools.public.deployment_smoke https://testnet-archive-web.vercel.app
```

Require both commands to succeed. Retain the JSON output, the public
interface browser test results, the production deployment identifier,
the full deployed SHA, and the UTC observation time. A manual alias
probe deliberately does not populate the deployment SHA field: the
provider metadata and promotion evidence must establish that separately.
If the deployment changes during verification, repeat the observations
for the new deployment rather than combining results from different
releases. Recheck applicable main CI for the deployed revision.

## Scope and failure handling

These smoke tests verify the static explorer, public specification,
and permanent URL behavior. They do not verify the separately deployed
API, import worker, database, retained objects, or historical completeness.
For enabled backend services, use the release readiness gates and the
[public service monitoring procedure](service-monitoring.md). Preserve
unavailable or unconfigured service observations rather than claiming
successful acceptance.

If a check fails, record the failing run and sanitized diagnostics,
investigate, and repeat the applicable checks after remediation. Do not
publish credentials, private endpoints, or raw production data in
release evidence. Follow the [incident recovery procedure](../../deploy/incident-recovery.md)
for a failed production release; do not promote or roll back merely to
obtain a green smoke result.
