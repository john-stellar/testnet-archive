# PostgreSQL verification and coverage

Verification results are reset-qualified observations of exact archival
objects, including the compressed SHA-256 and inclusive ledger bounds.
Store the method, outcome, actual observation time, and verifier version.
Failed or unavailable checks remain distinguishable from unattempted checks
(no observation). Do not include credentials or sensitive diagnostics in detail.

A passing `ledger_sequences` observation means the complete batch passed
local manifest byte integrity and decoded ledger sequence verification, as
required by `tools/publish/coverage.py`. Byte-only and header-hash checks
are separate methods. A passing sequence observation may be published in
`archive_coverage_ranges` in the same transaction as its verification result.
The foreign keys reject mismatched ranges, resets, digests, or non-passing
sequence evidence. The database records verifier claims; it does not run
the verifier itself.

Use `archive_current_coverage` for the latest published successful sequence
observations per object. Newer failed, unavailable, or unpublished sequence
checks suppress stale coverage; historical observations remain available.
Merge overlapping or adjacent inclusive intervals per reset before counting
ledgers. Missing coverage is unknown, not evidence of upstream absence or
irrecoverable loss. The separate source inventory records upstream listings.

Neither these tables nor the view assert consensus authenticity, transaction
execution correctness, or independent checkpoint anchoring. Those claims
require separate evidence. This migration establishes storage only; invoking
the verification tools and publishing results are separate ingestion tasks.

The [failed verification monitor](verification-alerts.md) polls persisted
failed observations using a read-only database connection. It alerts on newly
observed failures without running verifiers, changing results, or exposing
archive object identifiers. No observations remain unknown, not a clean bill
of health.
