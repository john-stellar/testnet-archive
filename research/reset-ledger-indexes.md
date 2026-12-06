# Reset-qualified ledger lookup indexes

Use a reset date together with the ledger sequence, never a sequence alone,
for exact lookups or bounded scans. PostgreSQL B-tree primary and unique
indexes already start with `(reset_date, ledger_sequence)` for the normalized
ledger headers, transaction envelopes and results, operations and results,
activity, contract events, diagnostics, and entry changes. The standalone
ingestion table uses `(reset_date, sequence)`. Do not add duplicate
two-column indexes over those existing prefixes.

Range-bearing tables use `(reset_date, first_ledger, last_ledger)` (source
inventory additionally leads with `source`). The forward migration adds
the missing import-batch and verification-result indexes; running the
standalone ingestion initializer also adds its batch range index to existing
databases. For a ledger contained in an inclusive range, use
`WHERE reset_date = %s AND first_ledger <= %s AND last_ledger >= %s`
with the same sequence for both bounds. For overlap, use the requested upper
bound and lower bound respectively. B-tree indexes narrow by reset and
range start, but may still scan multiple candidates; they do not enforce
nonoverlap or guarantee constant-time interval searches.

Keep source identity in source-inventory predicates. Use explicit
`ORDER BY` for deterministic ordering; indexes alone do not guarantee it.
The migration runner builds these indexes transactionally, which can block
writes to the affected tables during index creation. Schedule the upgrade
accordingly, particularly on large existing tables. CI checks index prefixes,
upgrade preservation, and index eligibility using PostgreSQL rather than
timing-dependent performance thresholds.
