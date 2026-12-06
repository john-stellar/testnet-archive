-- Public listing observations, not imported history.
CREATE TABLE source_scans (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source TEXT NOT NULL CHECK (length(source) > 0),
    observed_at TIMESTAMPTZ NOT NULL CHECK (isfinite(observed_at)),
    UNIQUE (source, id)
);

CREATE TABLE discovered_resets (
    source TEXT NOT NULL,
    reset_date DATE NOT NULL CHECK (reset_date BETWEEN DATE '0001-01-01' AND DATE '9999-12-31'),
    first_seen_scan BIGINT NOT NULL,
    last_seen_scan BIGINT NOT NULL,
    batch_count BIGINT NOT NULL CHECK (batch_count >= 0),
    size_bytes BIGINT NOT NULL CHECK (size_bytes >= 0),
    first_available_ledger BIGINT,
    last_available_ledger BIGINT,
    PRIMARY KEY (source, reset_date),
    FOREIGN KEY (source, first_seen_scan) REFERENCES source_scans(source, id),
    FOREIGN KEY (source, last_seen_scan) REFERENCES source_scans(source, id),
    CHECK (last_seen_scan >= first_seen_scan),
    CHECK (
        (batch_count = 0 AND size_bytes = 0
            AND first_available_ledger IS NULL AND last_available_ledger IS NULL)
        OR
        (batch_count > 0 AND size_bytes > 0
            AND first_available_ledger IS NOT NULL AND last_available_ledger IS NOT NULL
            AND first_available_ledger >= 2
            AND last_available_ledger BETWEEN first_available_ledger AND 4294967295)
    )
);

CREATE TABLE source_objects (
    source TEXT NOT NULL,
    reset_date DATE NOT NULL,
    object_key TEXT NOT NULL CHECK (length(object_key) > 0),
    relative_key TEXT NOT NULL CHECK (length(relative_key) BETWEEN 1 AND 128),
    first_ledger BIGINT NOT NULL CHECK (first_ledger >= 2),
    last_ledger BIGINT NOT NULL CHECK (last_ledger BETWEEN first_ledger AND 4294967295),
    size_bytes BIGINT NOT NULL CHECK (size_bytes > 0),
    compression TEXT NOT NULL CHECK (compression = 'zstd'),
    first_seen_scan BIGINT NOT NULL,
    last_seen_scan BIGINT NOT NULL,
    PRIMARY KEY (source, reset_date, object_key),
    UNIQUE (source, reset_date, relative_key),
    FOREIGN KEY (source, reset_date) REFERENCES discovered_resets(source, reset_date),
    FOREIGN KEY (source, first_seen_scan) REFERENCES source_scans(source, id),
    FOREIGN KEY (source, last_seen_scan) REFERENCES source_scans(source, id),
    CHECK (last_seen_scan >= first_seen_scan),
    CHECK (right(object_key, length(relative_key) + 12) =
        '/' || to_char(reset_date, 'YYYY-MM-DD') || '/' || relative_key)
);

CREATE INDEX source_objects_ledger_range
    ON source_objects(source, reset_date, first_ledger, last_ledger);
CREATE INDEX source_objects_latest_scan
    ON source_objects(source, last_seen_scan);
CREATE INDEX discovered_resets_latest_scan
    ON discovered_resets(source, last_seen_scan);

CREATE VIEW source_reset_status AS
    SELECT resets.*, first_scan.observed_at AS first_seen_at,
        last_scan.observed_at AS last_seen_at,
        latest.observed_at AS last_checked_at,
        resets.last_seen_scan = latest.id AS upstream_visible
    FROM discovered_resets AS resets
    JOIN source_scans AS first_scan ON (first_scan.source, first_scan.id) =
        (resets.source, resets.first_seen_scan)
    JOIN source_scans AS last_scan ON (last_scan.source, last_scan.id) =
        (resets.source, resets.last_seen_scan)
    JOIN LATERAL (
        SELECT id, observed_at FROM source_scans WHERE source = resets.source
        ORDER BY id DESC LIMIT 1
    ) AS latest ON true;

CREATE VIEW source_object_status AS
    SELECT objects.*, first_scan.observed_at AS first_seen_at,
        last_scan.observed_at AS last_seen_at,
        objects.last_seen_scan = latest.id AS listed_in_latest_scan
    FROM source_objects AS objects
    JOIN source_scans AS first_scan ON (first_scan.source, first_scan.id) =
        (objects.source, objects.first_seen_scan)
    JOIN source_scans AS last_scan ON (last_scan.source, last_scan.id) =
        (objects.source, objects.last_seen_scan)
    JOIN LATERAL (
        SELECT id FROM source_scans WHERE source = objects.source
        ORDER BY id DESC LIMIT 1
    ) AS latest ON true;
