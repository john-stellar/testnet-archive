# Security policy

## Scope and supported versions

Report suspected security vulnerabilities in the Stellar Testnet archive
repository and its operator-managed deployments, including the public
explorer and API, import and publication services, authorization boundaries,
archive integrity, and dependency or build infrastructure.

Security fixes target the current main branch and the currently supported
production deployment. Identify the affected revision or deployment when
known. Older copies and independently operated deployments do not receive
a guaranteed security backport. Historical coverage gaps, upstream reset
behavior, and documented verification limitations are not in themselves
security vulnerabilities. Report vulnerabilities in Stellar itself or
third-party services through their respective maintainers' reporting channels.

## Report privately

Use [GitHub private vulnerability reporting](https://github.com/john-stellar/testnet-archive/security/advisories/new)
if the repository offers the private reporting form. Sign in to GitHub and
confirm that the form is a private report, not a public issue.

If the form is unavailable, open a [public issue](https://github.com/john-stellar/testnet-archive/issues/new)
with only a generic request for a private security contact. Do not identify
the vulnerability, affected endpoint, impact, or evidence in that issue.
Wait for a verified maintainer to establish an appropriate private channel;
do not send sensitive details to an unverified respondent. If a trusted
private maintainer contact is already known, use it directly.

Include the affected component and revision, a concise description and
suspected impact, the observation time in UTC, relevant sanitized evidence,
and a safe way for maintainers to contact you. Distinguish confirmed
observations from hypotheses. Use redacted or synthetic data. Do not send
credentials, tokens, private keys, personal data, or copies of private
archive material. If such material was exposed, describe the category of
exposure without including its contents.

Do not disclose vulnerability details in public issues, pull requests,
commits, or public discussion while coordinating a fix.

## Responsible research

Use your own isolated development environment and synthetic fixtures.
Do not access other users' information, bypass access controls, alter
published historical records, disrupt services, or perform intrusive testing
on shared or production infrastructure. Stop and report unexpected exposure
without further accessing or retaining sensitive data. This policy does not
grant authorization to test systems you do not control or promise immunity,
payment, or a bug bounty.

## Response and coordinated disclosure

The repository maintainers should acknowledge private reports within seven
calendar days as an operational target, not a guaranteed service level.
Assign a responsible maintainer, record the report privately, confirm its
scope and impact, and prioritize remediation by severity and exposure.
Suspected active compromise or loss of archive integrity requires immediate
internal escalation under the [incident and recovery runbook](deploy/incident-recovery.md).

Keep report details and evidence access restricted to those who need them.
Coordinate a fix, regression coverage, deployment verification, and any
necessary user guidance with the responsible operators. Provide the reporter
with a status update at least every 14 calendar days while a confirmed
report is open, or agree on another cadence. If the acknowledgement target
is missed, follow up privately or use the generic contact-request fallback.

Agree on disclosure timing with the reporter based on remediation and
risk. Publish a sanitized GitHub security advisory or other appropriate
notice when a coordinated release is ready; include affected versions,
mitigation, and credit only with the reporter's consent. If remediation
is delayed, communicate the reason and reassess protective measures and
disclosure timing. Do not disclose sensitive evidence in advisories.

## Maintainer readiness

Before production acceptance, the repository owner must enable and verify
GitHub private vulnerability reporting, confirm that authorized maintainers
receive notifications, assign a primary and backup responder, and document
a private escalation contact in the operator roster. Exercise the process
with a non-sensitive tabletop report and confirm that the intake and
handoff work. Review these arrangements after ownership or hosting changes.
This file establishes the policy; it does not enable GitHub settings or
demonstrate that a live reporting channel is configured.
