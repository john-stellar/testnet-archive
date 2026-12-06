-- A muxed account is an exact unsigned 64-bit ID scoped to an Ed25519 key,
-- not a distinct on-ledger account. Preserve the existing base-account index.
CREATE TABLE muxed_account_ledger_activity (
    reset_date DATE NOT NULL,
    ledger_sequence BIGINT NOT NULL,
    account_id BYTEA NOT NULL,
    muxed_id NUMERIC NOT NULL CHECK (
        muxed_id BETWEEN 0 AND 18446744073709551615 AND muxed_id = trunc(muxed_id)),
    PRIMARY KEY (reset_date, ledger_sequence, account_id, muxed_id),
    FOREIGN KEY (reset_date, ledger_sequence, account_id)
        REFERENCES account_ledger_activity (reset_date, ledger_sequence, account_id)
        ON DELETE RESTRICT
);

CREATE INDEX muxed_account_ledger_history_idx
    ON muxed_account_ledger_activity
        (account_id, muxed_id, reset_date DESC, ledger_sequence DESC);

CREATE TABLE muxed_account_transaction_activity (
    reset_date DATE NOT NULL,
    ledger_sequence BIGINT NOT NULL,
    transaction_index BIGINT NOT NULL,
    account_id BYTEA NOT NULL,
    muxed_id NUMERIC NOT NULL,
    PRIMARY KEY (reset_date, ledger_sequence, transaction_index, account_id, muxed_id),
    FOREIGN KEY (reset_date, ledger_sequence, account_id, muxed_id)
        REFERENCES muxed_account_ledger_activity
            (reset_date, ledger_sequence, account_id, muxed_id) ON DELETE RESTRICT,
    FOREIGN KEY (reset_date, ledger_sequence, transaction_index, account_id)
        REFERENCES account_transaction_activity
            (reset_date, ledger_sequence, transaction_index, account_id) ON DELETE RESTRICT
);

CREATE INDEX muxed_account_transaction_history_idx
    ON muxed_account_transaction_activity
        (account_id, muxed_id, reset_date DESC, ledger_sequence DESC, transaction_index DESC);
CREATE INDEX muxed_account_transaction_ledger_idx
    ON muxed_account_transaction_activity (reset_date, ledger_sequence, account_id, muxed_id);
