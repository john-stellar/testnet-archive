-- The monitor filters by failed outcome and a bounded observation-time window.
CREATE INDEX archive_verification_failed_time_idx
    ON archive_verification_results (checked_at, id)
    WHERE outcome = 'failed';
