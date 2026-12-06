-- Retain exact event XDR and reset-qualified positions; do not deduplicate by payload.
CREATE TABLE archive_contract_events (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    reset_date DATE NOT NULL,
    ledger_sequence BIGINT NOT NULL CHECK (ledger_sequence BETWEEN 2 AND 4294967295),
    transaction_index BIGINT CHECK (transaction_index BETWEEN 0 AND 4294967295),
    event_stream TEXT NOT NULL CHECK (event_stream IN ('transaction', 'diagnostic', 'ledger')),
    event_index BIGINT NOT NULL CHECK (event_index BETWEEN 0 AND 4294967295),
    event_type INTEGER NOT NULL CHECK (event_type >= 0),
    contract_id BYTEA CHECK (octet_length(contract_id) = 32),
    in_successful_contract_call BOOLEAN,
    event_xdr BYTEA NOT NULL CHECK (
        octet_length(event_xdr) >= 4 AND octet_length(event_xdr) % 4 = 0
    ),
    CHECK ((event_stream = 'ledger') = (transaction_index IS NULL)),
    CHECK ((event_stream = 'diagnostic') = (in_successful_contract_call IS NOT NULL)),
    UNIQUE NULLS NOT DISTINCT (reset_date, ledger_sequence, transaction_index,
                               event_stream, event_index)
);

CREATE INDEX archive_contract_events_contract_idx
    ON archive_contract_events (reset_date, contract_id, ledger_sequence)
    WHERE contract_id IS NOT NULL;

CREATE INDEX archive_contract_events_type_idx
    ON archive_contract_events (reset_date, event_type, ledger_sequence);

CREATE TABLE archive_contract_event_topics (
    event_id BIGINT NOT NULL REFERENCES archive_contract_events (id) ON DELETE RESTRICT,
    topic_index BIGINT NOT NULL CHECK (topic_index BETWEEN 0 AND 4294967295),
    topic_xdr BYTEA NOT NULL CHECK (
        octet_length(topic_xdr) >= 4 AND octet_length(topic_xdr) % 4 = 0
    ),
    PRIMARY KEY (event_id, topic_index)
);

-- XDR topics can be larger than a PostgreSQL B-tree index tuple.
-- Use the digest for lookup and compare the original XDR to confirm equality.
CREATE INDEX archive_contract_event_topics_digest_idx
    ON archive_contract_event_topics (topic_index, sha256(topic_xdr));
