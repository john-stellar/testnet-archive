-- Verification observations refer to the exact archived bytes and reset.
ALTER TABLE archival_objects ADD CONSTRAINT archival_objects_verification_identity
    UNIQUE (archive_key, artifact_sha256, reset_date, first_ledger, last_ledger);

CREATE TABLE archive_verification_results (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    archive_key TEXT NOT NULL,
    artifact_sha256 TEXT NOT NULL,
    reset_date DATE NOT NULL,
    first_ledger BIGINT NOT NULL,
    last_ledger BIGINT NOT NULL,
    check_kind TEXT NOT NULL CHECK (check_kind IN (
        'byte_integrity', 'ledger_sequences', 'ledger_header_hashes'
    )),
    outcome TEXT NOT NULL CHECK (outcome IN ('passed', 'failed', 'unavailable')),
    checked_at TIMESTAMPTZ NOT NULL CHECK (isfinite(checked_at)),
    verifier_version TEXT NOT NULL CHECK (btrim(verifier_version) <> ''),
    detail TEXT,
    FOREIGN KEY (archive_key, artifact_sha256, reset_date, first_ledger, last_ledger)
        REFERENCES archival_objects (archive_key, artifact_sha256, reset_date,
                                     first_ledger, last_ledger)
        ON UPDATE RESTRICT ON DELETE RESTRICT,
    UNIQUE (id, reset_date, first_ledger, last_ledger, check_kind, outcome)
);

CREATE INDEX archive_verification_object_idx
    ON archive_verification_results (archive_key, check_kind, checked_at DESC, id DESC);

-- Coverage is a historical observation of a complete byte- and sequence-checked
-- batch, not a source listing, consensus proof, or assertion about missing data.
CREATE TABLE archive_coverage_ranges (
    verification_id BIGINT PRIMARY KEY,
    reset_date DATE NOT NULL,
    first_ledger BIGINT NOT NULL,
    last_ledger BIGINT NOT NULL,
    check_kind TEXT NOT NULL DEFAULT 'ledger_sequences'
        CHECK (check_kind = 'ledger_sequences'),
    outcome TEXT NOT NULL DEFAULT 'passed' CHECK (outcome = 'passed'),
    FOREIGN KEY (verification_id, reset_date, first_ledger, last_ledger,
                 check_kind, outcome)
        REFERENCES archive_verification_results
            (id, reset_date, first_ledger, last_ledger, check_kind, outcome)
        ON UPDATE RESTRICT ON DELETE RESTRICT
);

CREATE INDEX archive_coverage_reset_range_idx
    ON archive_coverage_ranges (reset_date, first_ledger, last_ledger);

-- A later failure or unavailable check suppresses current coverage for its
-- object; historical observations are retained. ID breaks timestamp ties.
CREATE VIEW archive_current_coverage AS
    SELECT coverage.reset_date, coverage.first_ledger, coverage.last_ledger,
           result.archive_key, result.artifact_sha256, result.checked_at
    FROM archive_coverage_ranges AS coverage
    JOIN archive_verification_results AS result ON result.id = coverage.verification_id
    WHERE NOT EXISTS (
        SELECT 1 FROM archive_verification_results AS newer
        WHERE newer.archive_key = result.archive_key
          AND newer.check_kind = result.check_kind
          AND (newer.checked_at, newer.id) > (result.checked_at, result.id)
    );
