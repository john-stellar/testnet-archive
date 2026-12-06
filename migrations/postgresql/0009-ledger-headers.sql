-- Reset-qualified ledger headers; raw canonical XDR preserves all protocol fields.
CREATE TABLE archive_ledger_headers (
    reset_date DATE NOT NULL,
    ledger_sequence BIGINT NOT NULL CHECK (ledger_sequence BETWEEN 1 AND 4294967295),
    ledger_hash BYTEA NOT NULL CHECK (octet_length(ledger_hash) = 32),
    previous_ledger_hash BYTEA NOT NULL CHECK (octet_length(previous_ledger_hash) = 32),
    close_time NUMERIC(20, 0) NOT NULL CHECK (close_time BETWEEN 0 AND 18446744073709551615),
    ledger_version BIGINT NOT NULL CHECK (ledger_version BETWEEN 0 AND 4294967295),
    header_xdr BYTEA NOT NULL CHECK (octet_length(header_xdr) > 0),
    PRIMARY KEY (reset_date, ledger_sequence),
    UNIQUE (reset_date, ledger_hash),
    CHECK (ledger_hash = sha256(header_xdr))
);

CREATE INDEX archive_ledger_headers_close_time_idx
    ON archive_ledger_headers (reset_date, close_time, ledger_sequence);
