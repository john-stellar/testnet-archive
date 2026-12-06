-- Derived typed contract references, not invocation or event counts.
-- Store the 32-byte contract ID, not its StrKey encoding or Wasm hash.
CREATE TABLE contract_ledger_activity (
    reset_date DATE NOT NULL CHECK (reset_date BETWEEN DATE '0001-01-01' AND DATE '9999-12-31'),
    ledger_sequence BIGINT NOT NULL CHECK (ledger_sequence BETWEEN 2 AND 4294967295),
    contract_id BYTEA NOT NULL CHECK (octet_length(contract_id) = 32),
    PRIMARY KEY (reset_date, ledger_sequence, contract_id)
);

CREATE INDEX contract_ledger_activity_history_idx
    ON contract_ledger_activity (contract_id, reset_date DESC, ledger_sequence DESC);

-- Transaction positions are zero-based application order, not envelope hash order.
CREATE TABLE contract_transaction_activity (
    reset_date DATE NOT NULL,
    ledger_sequence BIGINT NOT NULL,
    transaction_index BIGINT NOT NULL CHECK (transaction_index BETWEEN 0 AND 4294967295),
    contract_id BYTEA NOT NULL,
    PRIMARY KEY (reset_date, ledger_sequence, transaction_index, contract_id),
    FOREIGN KEY (reset_date, ledger_sequence, contract_id)
        REFERENCES contract_ledger_activity (reset_date, ledger_sequence, contract_id)
        ON DELETE RESTRICT
);

CREATE INDEX contract_transaction_activity_history_idx
    ON contract_transaction_activity
        (contract_id, reset_date DESC, ledger_sequence DESC, transaction_index DESC);
CREATE INDEX contract_transaction_activity_ledger_idx
    ON contract_transaction_activity (reset_date, ledger_sequence, contract_id);
