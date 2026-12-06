-- Durable import queue and ordered whole-object processing checkpoints.
CREATE TABLE import_jobs (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    scan_id BIGINT NOT NULL REFERENCES source_scans(id),
    total_objects INTEGER NOT NULL CHECK (total_objects > 0),
    next_object INTEGER NOT NULL DEFAULT 0
        CHECK (next_object >= 0 AND next_object <= total_objects),
    state TEXT NOT NULL DEFAULT 'queued'
        CHECK (state IN ('queued', 'running', 'pausing', 'paused',
                         'canceling', 'canceled', 'completed', 'failed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (updated_at >= created_at),
    CHECK (state <> 'completed' OR next_object = total_objects),
    UNIQUE (id, total_objects)
);

CREATE INDEX import_jobs_state_id_idx ON import_jobs (state, id);

CREATE TABLE import_batches (
    job_id BIGINT NOT NULL,
    total_objects INTEGER NOT NULL,
    batch_index INTEGER NOT NULL CHECK (batch_index >= 0 AND batch_index < total_objects),
    reset_date DATE NOT NULL CHECK (reset_date BETWEEN DATE '0001-01-01' AND DATE '9999-12-31'),
    object_key TEXT NOT NULL CHECK (object_key <> ''),
    first_ledger BIGINT NOT NULL CHECK (first_ledger >= 2),
    last_ledger BIGINT NOT NULL
        CHECK (last_ledger >= first_ledger AND last_ledger <= 4294967295),
    size_bytes BIGINT NOT NULL CHECK (size_bytes > 0),
    state TEXT NOT NULL DEFAULT 'queued'
        CHECK (state IN ('queued', 'running', 'completed', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (job_id, batch_index),
    UNIQUE (job_id, reset_date, object_key),
    FOREIGN KEY (job_id, total_objects)
        REFERENCES import_jobs (id, total_objects) ON DELETE RESTRICT
);

CREATE INDEX import_batches_state_idx ON import_batches (job_id, state, batch_index);
