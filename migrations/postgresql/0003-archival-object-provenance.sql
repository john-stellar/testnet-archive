-- Logical archival objects and independently retained capture provenance.
-- Physical replicas remain in archive_storage_objects (migration 0001).
CREATE TABLE archival_objects (
    archive_key TEXT PRIMARY KEY,
    reset_date DATE NOT NULL CHECK (reset_date BETWEEN DATE '0001-01-01' AND DATE '9999-12-31'),
    relative_key TEXT NOT NULL CHECK (
        length(relative_key) BETWEEN 1 AND 128 AND relative_key ~ '^([A-Fa-f0-9]{8}--[0-9]+-[0-9]+/)?[A-Fa-f0-9]{8}--[0-9]+(-[0-9]+)?[.]xdr[.]zstd?$'
    ),
    first_ledger BIGINT NOT NULL,
    last_ledger BIGINT NOT NULL,
    artifact_sha256 TEXT NOT NULL CHECK (artifact_sha256 ~ '^[0-9a-f]{64}$'),
    size_bytes BIGINT NOT NULL CHECK (size_bytes > 0),
    network_id TEXT NOT NULL CHECK (network_id ~ '^[0-9a-f]{64}$'),
    compression TEXT NOT NULL CHECK (compression = 'zstd'),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (archive_key = to_char(reset_date, 'YYYY-MM-DD') || '/' || relative_key),
    CHECK (first_ledger BETWEEN 2 AND last_ledger AND last_ledger <= 4294967295),
    UNIQUE (archive_key, artifact_sha256)
);

CREATE INDEX archival_objects_reset_range_idx
    ON archival_objects (reset_date, first_ledger, last_ledger);

CREATE TABLE archive_object_provenance (
    manifest_sha256 TEXT PRIMARY KEY CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$'),
    archive_key TEXT NOT NULL,
    artifact_sha256 TEXT NOT NULL,
    source_uri TEXT NOT NULL CHECK (btrim(source_uri) <> ''),
    captured_at TIMESTAMPTZ NOT NULL CHECK (isfinite(captured_at)),
    manifest_schema TEXT NOT NULL CHECK (manifest_schema = 'stellar-testnet-backref-v1'),
    verification_scope TEXT NOT NULL CHECK (
        verification_scope = 'local byte integrity only; NOT consensus authenticity'
    ),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (archive_key, artifact_sha256)
        REFERENCES archival_objects (archive_key, artifact_sha256)
        ON UPDATE RESTRICT ON DELETE RESTRICT
);

CREATE INDEX archive_object_provenance_object_idx
    ON archive_object_provenance (archive_key, captured_at);
