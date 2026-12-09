-- Public cross-reset ledger-sequence searches need a sequence-leading index.
-- Reset-scoped lookups continue using the existing primary key.
CREATE INDEX archive_ledger_headers_sequence_search_idx
    ON archive_ledger_headers (ledger_sequence, reset_date DESC);
