-- Derived account references, not historical balance snapshots.
-- Use canonical Ed25519 public key bytes, including the base key of muxed accounts.
CREATE TABLE account_ledger_activity (
    reset_date DATE NOT NULL CHECK (reset_date BETWEEN DATE '0001-01-01' AND DATE '9999-12-31'),
    ledger_sequence BIGINT NOT NULL CHECK (ledger_sequence BETWEEN 2 AND 4294967295),
    account_id BYTEA NOT NULL CHECK (octet_length(account_id) = 32),
    PRIMARY KEY (reset_date, ledger_sequence, account_id)
);

CREATE INDEX account_ledger_activity_history_idx
    ON account_ledger_activity (account_id, reset_date DESC, ledger_sequence DESC);

-- A transaction reference must also belong to the corresponding ledger.
-- transaction_index is the zero-based application-order position, not hash order.
CREATE TABLE account_transaction_activity (
    reset_date DATE NOT NULL,
    ledger_sequence BIGINT NOT NULL,
    transaction_index BIGINT NOT NULL CHECK (transaction_index BETWEEN 0 AND 4294967295),
    account_id BYTEA NOT NULL,
    PRIMARY KEY (reset_date, ledger_sequence, transaction_index, account_id),
    FOREIGN KEY (reset_date, ledger_sequence, account_id)
        REFERENCES account_ledger_activity (reset_date, ledger_sequence, account_id)
        ON DELETE RESTRICT
);

CREATE INDEX account_transaction_activity_history_idx
    ON account_transaction_activity
        (account_id, reset_date DESC, ledger_sequence DESC, transaction_index DESC);
CREATE INDEX account_transaction_activity_ledger_idx
    ON account_transaction_activity (reset_date, ledger_sequence, account_id);
