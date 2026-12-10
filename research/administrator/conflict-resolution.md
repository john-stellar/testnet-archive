# Administrator historical conflict resolution

This procedure applies to an upstream object version conflict or a rejected
historical ingestion batch that disagrees with an existing reset-qualified
record. It is an operator runbook, not a new administrator API or permission
to edit committed history. Only authorized archive administrators may
approve recovery; use a separate reviewer for a proposed recovery cutover.

## 1. Contain and identify

- Record the affected reset date, exact relative source key (including any
  partition), inclusive ledger range, conflicting ledger sequences if known,
  job ID, failure time in UTC, and existing publication references.
- Pause or cancel affected active jobs using the
  [import job controls](../imports/jobs.md). Failed jobs are terminal; do not
  keep queuing them automatically. Stop all writers and affected publication
  processes before taking a consistent evidence snapshot or attempting
  recovery. Pause is cooperative and may finish an in-flight object; confirm
  quiescence, including scheduled collection, before proceeding.
- Preserve the existing canonical artifact, original manifest, database
  snapshot, catalog, and last successful publication. Retain quarantine
  evidence separately in restricted storage; never place it in the public
  web root or canonical backup discovery tree. Do not remove reservations,
  evidence, or committed rows to make a retry succeed.

## 2. Inspect and verify

Identify which of the following private evidence formats applies:

- Collector: a hidden `.<batch-name>.conflict-<observed-sha256>` directory
  beside the backup, containing `artifact.bin` and `conflict.json`. Inspect
  the source URI, original and observed digests, size, and response headers.
  See [conflicting upstream versions](../conflicting-object-versions.md).
- Ingestion: `.ledger-quarantine/<evidence-digest>/` beside the input,
  containing `artifact.bin`, `manifest.bin`, and `rejection.json`.
  Inspect the rejection classification, artifact name, sizes, and digests.
  The original transaction failed; neither coverage nor statistics should
  advance. See [transactional ingestion](../transactional-ingestion.md).

Work on private copies, not the original files. Recompute SHA-256 and byte
lengths and compare with the evidence metadata and canonical manifest;
for ingestion also verify the evidence directory name against the exact
rejection report bytes. Reject unsafe paths, missing or altered evidence,
and mismatched reset/key/range identities. Treat those as unresolved
incidents, not authority to replace data. A transient SQL or network failure
without complete evidence is not a proven historical conflict.

Compare canonical and candidate bytes against separately retained trusted
artifact and manifest pins, using the
[independent digest verification procedure](../independent-archive-digests.md)
on isolated copies with their original layout. Never generate replacement
expected pins from either disputed copy. Where available, verify header
continuity against an independent reset-qualified checkpoint using
[checkpoint verification](../checkpoint-verification.md); compare decoded
ledger XDR and projected counts for overlapping sequences within the same
reset. Equal lengths, response headers, internal consistency, and header
chain verification alone do not prove authenticity of all execution metadata.

## 3. Decide and record

Maintain a private, durable incident record separate from the archive
publication and quarantine directories. Record the administrator's identity,
UTC decision time, case/job identifiers, reset/key/ranges, canonical and
candidate digests, evidence locations, verification results and their limits,
decision, rationale, reviewer if applicable, and follow-up actions.
Do not include credentials, authorization headers, or raw ledger payloads
in the record. The [administrator request audit log](audit-log.md) can
corroborate job controls but is not an operation-level resolution record.

Choose one disposition:

- **Retain existing history:** independent evidence supports the canonical
  copy and not the incoming version. Keep the rejected candidate and decision
  record; do not retry the disputed bytes or publish them.
- **Correct and retry:** a verified input or corrected source selection agrees
  with all existing identities and bytes. Queue a new selection or ingest the
  verified artifact through the normal immutable writer. Keep the failed job
  and quarantine evidence. A repeat conflict returns to investigation.
- **Recover an independently verified archive:** evidence establishes that
  existing storage is corrupt or incomplete. Do not overwrite the working
  artifact, update existing ledger rows, repin disputed bytes, or create a
  substitute reset. Follow [archive recovery](../backup-recovery.md) and
  [database restoration](../database/restoration.md) in fresh private storage
  and a fresh database. Retain the old archive and all conflicting observations.
  Validate complete coverage, exact reset-qualified identities, provenance,
  and unaffected history before independently reviewed cutover. If trustworthy
  recovery cannot preserve prior verified history, leave the case unresolved.
- **Unresolved:** evidence is missing, contradictory, or insufficient to
  distinguish the versions. Keep both observations private, retain the last
  verified publication (or withhold affected data if its integrity is in
  doubt), and seek independent evidence. Do not choose based on recency.

For incorrect derived ingestion fields or aggregate statistics with intact
original evidence, use the [derived database rebuild](../transactional-ingestion.md#correct-derived-database-records)
after preserving the verified originals and pre-correction backup. Do not
use it to resolve disagreement in original XDR or artifact identities.

## 4. Validate and close

Before resuming writers or changing publication, require successful applicable
pin and decoded sequence audits, compare committed ledger and batch identities
and statistics with the preserved baseline, reconcile storage and database
references, and verify that unaffected resets, coverage, and public permanent
references are unchanged. Any legitimate additive coverage must be explicitly
accounted for. Use the normal verified publication path only after validation;
never publish quarantined evidence. Record the exact validation results,
review approval, resumed job IDs, and publication change (if any) in the
incident record. Keep evidence, decisions, and prior snapshots under the
private archive retention policy; closure does not authorize deleting them.

Existing archive-integrity and PostgreSQL ledger-ingestion tests exercise
immutable conflict rejection, quarantine deduplication, and transaction
rollback. This runbook adds no automatic conflict promotion or production
mutation endpoint. An actual recovery and cutover require operator-controlled
independent evidence, backups, and approval.
