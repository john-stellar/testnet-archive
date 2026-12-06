-- Operation identity follows the reset-qualified ledger and transaction position.
CREATE TABLE archive_operations (
    reset_date DATE NOT NULL,
    ledger_sequence BIGINT NOT NULL CHECK (ledger_sequence BETWEEN 2 AND 4294967295),
    transaction_index INTEGER NOT NULL CHECK (transaction_index >= 0),
    operation_index INTEGER NOT NULL CHECK (operation_index >= 0),
    transaction_hash BYTEA NOT NULL CHECK (octet_length(transaction_hash) = 32),
    operation_type INTEGER NOT NULL CHECK (operation_type >= 0),
    operation_xdr BYTEA NOT NULL CHECK (
        octet_length(operation_xdr) > 0 AND octet_length(operation_xdr) % 4 = 0
    ),
    PRIMARY KEY (reset_date, ledger_sequence, transaction_index, operation_index)
);

CREATE INDEX archive_operations_transaction_hash_idx
    ON archive_operations (reset_date, transaction_hash, ledger_sequence,
                           transaction_index, operation_index);

CREATE INDEX archive_operations_type_idx
    ON archive_operations (reset_date, operation_type, ledger_sequence,
                           transaction_index, operation_index);

-- An operation may have no recorded result (e.g. an unapplied transaction).
CREATE TABLE archive_operation_results (
    reset_date DATE NOT NULL,
    ledger_sequence BIGINT NOT NULL,
    transaction_index INTEGER NOT NULL,
    operation_index INTEGER NOT NULL,
    result_code INTEGER NOT NULL,
    result_xdr BYTEA NOT NULL CHECK (
        octet_length(result_xdr) > 0 AND octet_length(result_xdr) % 4 = 0
    ),
    PRIMARY KEY (reset_date, ledger_sequence, transaction_index, operation_index),
    FOREIGN KEY (reset_date, ledger_sequence, transaction_index, operation_index)
        REFERENCES archive_operations (reset_date, ledger_sequence,
                                       transaction_index, operation_index)
);
