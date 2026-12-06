-- Baseline compatible with the archive storage location catalog.
CREATE TABLE IF NOT EXISTS archive_storage_objects (
    endpoint TEXT NOT NULL CHECK (endpoint <> ''),
    bucket TEXT NOT NULL CHECK (bucket <> ''),
    object_key TEXT NOT NULL CHECK (object_key <> ''),
    archive_key TEXT NOT NULL CHECK (archive_key <> ''),
    size_bytes BIGINT NOT NULL CHECK (size_bytes >= 0),
    version_id TEXT CHECK (version_id <> ''),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (endpoint, bucket, object_key)
);

CREATE INDEX IF NOT EXISTS archive_storage_objects_archive_key_idx
    ON archive_storage_objects (archive_key);
