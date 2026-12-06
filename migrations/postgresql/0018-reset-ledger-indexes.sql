-- Exact reset/ledger lookups already use composite primary or unique keys.
-- Index range-bearing tables whose existing indexes start with other identities.
CREATE INDEX import_batches_reset_range_idx
    ON import_batches (reset_date, first_ledger, last_ledger);

CREATE INDEX archive_verification_reset_range_idx
    ON archive_verification_results (reset_date, first_ledger, last_ledger);
