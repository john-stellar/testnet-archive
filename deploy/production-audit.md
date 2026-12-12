# Final production functionality and security audit

## Assessment, 2026-12-12

Decision: **NOT ACCEPTED — production evidence incomplete.**

The repository review was pinned to
`aa3eec6281fe20d81a85c9aaae129768a6e4c4ad`. At observation, the commit's
check runs contained one success and 29 cancellations; its separate Vercel
status was successful. This is not a passing full CI run. The default branch
was advancing during the review. Recheck the exact release candidate before
acceptance; do not combine unrelated revisions' results into a release pass.

The following is a control and evidence review, not a penetration test,
certification of the live deployment, or authorization to change production.
No private credentials, production databases, private archive bytes, or
administrator sessions were inspected. No production imports, interruptions,
restores, or changes were performed. The local checkout was unavailable
because GitHub DNS resolution failed; repository evidence was read through
the authorized GitHub connection.

### Repository evidence reviewed

These merged changes establish relevant procedures and acceptance coverage.
Their scope does not establish the corresponding live production result.

| Area | Evidence at review | Limitation |
| --- | --- | --- |
| Historical import | [PR 392](https://github.com/john-stellar/testnet-archive/pull/392), merged e5eaf5785922b1c80911f129d478a3ff8623c6da | Bounded real historical fixture in disposable infrastructure, not a production import. |
| Public ledger search and browsing | [PR 396](https://github.com/john-stellar/testnet-archive/pull/396), merged 7069190d94966300817d56a4e34023ac6cb88419 | Database fixture acceptance; hosted API and published records still need evidence. |
| Permanent references | [PR 394](https://github.com/john-stellar/testnet-archive/pull/394), merged 7a1098df1cded8acdf2252bbcc4f096b412be373 | Route tests do not prove coverage or retained bytes. |
| Original artifact delivery | [PR 395](https://github.com/john-stellar/testnet-archive/pull/395), merged 638dd7fa553dfd27f6341ae46d045dc8c05b1cc7 | Synthetic HTTP acceptance; live publication and independent digest comparison not established. |
| Incident response | [PR 383](https://github.com/john-stellar/testnet-archive/pull/383), merged 039c0ec3bd0964f2bbc27c7bcadce451445c6009 | Documented runbook, not an executed production recovery. |
| Vulnerability reporting | [PR 391](https://github.com/john-stellar/testnet-archive/pull/391), merged 21eba45b307542afe8e9b1da9e4eafad262b89c7 | Policy published; private intake and notification readiness not verified. |

At the preceding PR review in this assessment, association checks
([PR 393](https://github.com/john-stellar/testnet-archive/pull/393)),
independent artifact verification
([PR 397](https://github.com/john-stellar/testnet-archive/pull/397)),
second-reset isolation
([PR 398](https://github.com/john-stellar/testnet-archive/pull/398)),
and supervised interruption
([PR 399](https://github.com/john-stellar/testnet-archive/pull/399))
were open. These are historical observations, not permanent claims about
their status. Verify their final integration and checks on the release
candidate. No live acceptance evidence was established for overlapping
imports, recovery, or production performance either.

## Release acceptance matrix

A service owner must collect evidence for every gate below using the
[coordinated release procedure](README.md#release-ordering) and
[environment isolation](environments.md). Repository tests demonstrate
implementation behavior under their test conditions; operator evidence
establishes the actual deployed configuration and observed behavior.

| Gate | Required evidence | Procedure |
| --- | --- | --- |
| F1 — Historical import | Approved bounded production import, durable completion and retained original bytes, independent verification, public record availability | [Import workflow](../research/imports/administrator-workflow.md) |
| F2 — Public records | Known imported reset-qualified ledgers, correct associations and coverage, consistent search, details, and anonymous API responses | [Browsing](../research/public/browsing-and-searching.md), [REST API](../research/public/rest-api.md) |
| F3 — Permanent links and bytes | Both public origins retain representative reference identities; published original artifacts match independent pins | [URL specification](../research/permanent/url-specification.md), [artifact delivery](../research/public/artifact-downloads.md) |
| F4 — Deduplication and reset isolation | Approved overlapping and second-reset imports preserve existing records, bytes, and identities | [Selection coverage](../research/imports/selection-coverage.md) |
| F5 — Recovery | Controlled interruption and resume, backup restoration in isolated infrastructure, verified continuity, documented rollback readiness | [Job controls](../research/imports/jobs.md), [hosting loss recovery](hosting-loss-recovery.md), [rollback](rollback.md) |
| F6 — Availability and performance | Fresh monitoring observations, bounded representative query measurements, browser regression and accessibility results, funded capacity limits | [Monitoring](../research/public/service-monitoring.md), [query load](../research/public/query-load.md), [database benchmarks](../research/database/query-benchmarks.md) |
| S1 — Access and isolation | Operator attestations of least privilege, independent environments, protected administrator ingress, and read-only public service; isolated regression results | [Service isolation](../research/public/service-isolation.md), [database roles](../research/postgres/roles.md), [storage permissions](../research/storage/permissions.md) |
| S2 — Public interface | Production smoke results for the actual revision and both approved public origins; HTTPS and browser security control evidence | [Deployment smoke](../research/public/deployment-smoke.md), [content security policy](../research/public/content-security-policy.md) |
| S3 — Dependency and release assurance | Completed dependency and supply-chain checks on the candidate; reviewed findings, remediation, and verified artifact provenance | [Security workflow](../.github/workflows/dependency-security.yml) |
| S4 — Incident and disclosure readiness | Named accountable operators, private intake verified, notification and escalation exercise, restricted evidence retention | [Incident response](incident-recovery.md), [security policy](../SECURITY.md) |

For the initial assessment all production gates remain unverified.
Use existing authorized checks and sanitized provider attestations; do not
probe third-party systems, use live credentials in CI, perform intrusive
production testing, or publish detailed security findings in Git. Use
disposable fixtures for adverse-condition tests. Schedule any approved
production state-changing exercise separately with the responsible operator
and a recovery plan.

## Decision record

Create a restricted acceptance record for the exact reviewed release with
the following fields:

- Full Git revision and deployed component revisions; environment; UTC
  observation time; accountable operator and independent reviewer.
- For each gate F1–F6 and S1–S4: status (pass, fail, or unverified),
  observed outcome, evidence reference, revision/environment binding,
  responsible owner, and any remediation or retest requirement.
- Outstanding findings and severity; remediation owner and target;
  evidence of closure or explicit risk decision. Keep sensitive details
  in the restricted incident or vulnerability reporting channel.
- Final decision (accepted or not accepted), decision time, reviewer, and
  next review trigger.

A skipped, cancelled, stale, inaccessible, or incomplete check is not
positive evidence. Reject acceptance if any required gate is failed or
unverified, if a material security or integrity finding is unresolved, or
if the reviewed revision differs from the deployment. A risk decision
cannot substitute for missing required evidence. Repeat affected gates
after code, configuration, provider, or data publication changes.

Until all required evidence is collected, retain the last verified release
and do not represent the new candidate as production-accepted. An audit
report with a not-accepted decision may be committed without authorizing
promotion or declaring production readiness.
