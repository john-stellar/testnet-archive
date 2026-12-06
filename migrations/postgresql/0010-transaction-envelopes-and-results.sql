-- Transaction identity is qualified by reset, ledger, and zero-based apply order.
-- Keep exact XDR bytes, including fee-bump envelopes and failed results.
CREATE TABLE transaction_envelopes (
    reset_date DATE NOT NULL CHECK (reset_date BETWEEN DATE '0001-01-01' AND DATE '9999-12-31'),
    ledger_sequence BIGINT NOT NULL CHECK (ledger_sequence BETWEEN 2 AND 4294967295),
    transaction_index BIGINT NOT NULL CHECK (transaction_index BETWEEN 0 AND 4294967295),
    transaction_hash BYTEA NOT NULL CHECK (octet_length(transaction_hash) = 32),
    envelope_xdr BYTEA NOT NULL CHECK (
        octet_length(envelope_xdr) >= 4 AND octet_length(envelope_xdr) % 4 = 0
    ),
    PRIMARY KEY (reset_date, ledger_sequence, transaction_index),
    UNIQUE (reset_date, ledger_sequence, transaction_hash)
);

CREATE INDEX transaction_envelopes_hash_idx
    ON transaction_envelopes (transaction_hash, reset_date);

CREATE TABLE transaction_results (
    reset_date DATE NOT NULL,
    ledger_sequence BIGINT NOT NULL,
    transaction_index BIGINT NOT NULL,
    result_xdr BYTEA NOT NULL CHECK (
        octet_length(result_xdr) >= 4 AND octet_length(result_xdr) % 4 = 0
    ),
    PRIMARY KEY (reset_date, ledger_sequence, transaction_index),
    FOREIGN KEY (reset_date, ledger_sequence, transaction_index)
        REFERENCES transaction_envelopes (reset_date, ledger_sequence, transaction_index)
        ON DELETE RESTRICT
);
