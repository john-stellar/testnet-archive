# Contributing to Stellar Testnet archive

Contributions to collection, verification, historical indexing, the public
explorer, tests, and documentation are welcome. Keep changes focused and
preserve the distinction between observed, retained, decoded, and verified
history. An archive of Testnet is not a live network state service.

## Before starting

- Check existing issues and pull requests for overlapping work. For a bug,
  report the expected and actual behavior, the affected revision, and a
  minimal reproducible example. Include the reset date and exact record or
  source identifier when relevant, rather than an ambiguous ledger number.
- For a substantial change, discuss the intended scope, compatibility,
  data-integrity implications, and test approach before implementation.
- Start from an up-to-date `main` checkout, create a separate topic branch,
  and leave unrelated changes out of the diff. Follow any applicable
  repository instructions and the conventions of the files being changed.
- Use the repository issue tracker for ordinary bugs and proposals. For a
  suspected security issue or exposed credential, contact a maintainer
  privately through an available private reporting channel; do not include
  sensitive details in public issues, commits, or pull requests.

## Development and tests

Follow the [local development bootstrap](deploy/development/README.md) for
Python 3.12, Node.js 22, and an isolated virtual environment. From the
repository root, run the baseline offline suites:

```sh
python3.12 tools/development/bootstrap.py
.venv/bin/python -m unittest discover -s tests -t . -v
node --test tests/*.test.mjs tests/*/*.test.mjs
```

Use the Windows command variants documented in the bootstrap guide if
needed. Match existing module and test layout, use descriptive names, and
avoid unrelated formatting changes or new dependencies without a clear
reason. Keep dependencies consistent with the repository's pinned profiles.

- Add a regression test for bug fixes and tests for new behavior, including
  malformed inputs, unavailable data, and boundary cases where applicable.
  Prefer small, deterministic fixtures and temporary directories.
- For database work, use the [separate local PostgreSQL testing cluster](deploy/postgres/README.md)
  and the relevant integration workflow. For browser behavior, follow the
  bootstrap guide and the [browser regression](.github/workflows/browser-regression.yml)
  and [accessibility](.github/workflows/browser-accessibility.yml) workflows.
- The [Archive integrity workflow](.github/workflows/archive-integrity.yml)
  also exercises Python 3.10, 3.12, and 3.14, the frontend, and selected live
  public-source observations. The offline baseline is not a substitute for
  all applicable integration and CI checks. Report any checks you could not
  run and why.

## Archive integrity and public contracts

- Preserve exact source bytes and provenance, reset-qualified identities,
  original record ordering, and exact integer representations. Do not
  silently replace conflicting observations or infer historical data from
  current network state. Follow the [record verification](research/ledger/record-verification.md)
  and [historical field availability](research/historical/field-availability.md)
  specifications when changing evidence or projections.
- Keep unknown, unimported, unavailable, unsupported, and genuinely empty
  results distinct. A digest match, successful decode, or source listing
  alone does not prove consensus authenticity or complete historical coverage.
- For public API changes, follow the [compatibility policy](research/public/api-compatibility.md),
  update the affected contract documentation and [OpenAPI specification](web/openapi.json),
  and retain regression coverage for existing clients. Preserve
  [permanent URLs](research/permanent/url-specification.md) and reset-qualified
  identifiers.
- For schema changes, follow the [migration procedure](research/database/migrations.md).
  Add a new ordered migration rather than editing an applied migration;
  test upgrade behavior and compatibility with existing service versions.
- Keep public reads separate from administrative writes and production
  resources separate from development and testing, as described in the
  [infrastructure runbook](deploy/README.md) and
  [public service isolation guide](research/public/service-isolation.md).

## Data and credentials

Use synthetic or explicitly public, bounded fixtures. Never commit
credentials, connection strings containing secrets, environment contents,
private logs, generated indexes, collected backups, or production data.
Sanitize diagnostics before sharing them. Run tests only against disposable
local services unless the relevant documented workflow specifically calls
for an approved public read. A contribution does not authorize deployment,
live imports, production migrations, or changes to retention or access.

## Pull requests

Open a focused PR against `main` with a concise imperative title. Describe
what changed, why, the linked issue or checklist item if applicable, and
the tests run (including any failures or limitations). Explain compatibility,
migration, or evidence implications when relevant; include screenshots
for visible interface changes where useful.

Before requesting review:

- Review the complete diff, including generated files and fixture sizes.
- Update affected documentation and add or update regression coverage.
- Run applicable tests and address CI failures; do not disable checks merely
  to obtain a passing result.
- Respond to review findings with scoped follow-up commits, preserve
  unrelated work, and resolve conflicts without discarding either side.
- Confirm the PR is ready and required checks pass before requesting a merge.
  Maintainers handle release and operational acceptance separately.

Keep discussions respectful and technical, and acknowledge the contributions
of other authors. Report uncertainty explicitly rather than overstating
what a test or archival observation establishes.
