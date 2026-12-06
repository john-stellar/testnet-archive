-- DiagnosticEvent is a transaction-level observation, not a committed event.
CREATE TABLE diagnostic_events (
    reset_date DATE NOT NULL CHECK (
        reset_date BETWEEN DATE '0001-01-01' AND DATE '9999-12-31'
    ),
    ledger_sequence BIGINT NOT NULL CHECK (ledger_sequence BETWEEN 2 AND 4294967295),
    transaction_index BIGINT NOT NULL CHECK (transaction_index BETWEEN 0 AND 4294967295),
    diagnostic_index BIGINT NOT NULL CHECK (diagnostic_index BETWEEN 0 AND 4294967295),
    transaction_hash BYTEA NOT NULL CHECK (octet_length(transaction_hash) = 32),
    in_successful_contract_call BOOLEAN NOT NULL,
    event_type INTEGER NOT NULL CHECK (event_type >= 0),
    contract_id BYTEA CHECK (octet_length(contract_id) = 32),
    diagnostic_xdr BYTEA NOT NULL CHECK (
        octet_length(diagnostic_xdr) >= 28 AND octet_length(diagnostic_xdr) % 4 = 0
        AND substring(diagnostic_xdr FROM 1 FOR 4) =
            CASE WHEN in_successful_contract_call THEN decode('00000001', 'hex')
                 ELSE decode('00000000', 'hex') END
    ),
    PRIMARY KEY (reset_date, ledger_sequence, transaction_index, diagnostic_index)
);

CREATE INDEX diagnostic_events_transaction_hash_idx
    ON diagnostic_events (transaction_hash, reset_date, ledger_sequence,
                          transaction_index, diagnostic_index);
CREATE INDEX diagnostic_events_contract_idx
    ON diagnostic_events (contract_id, reset_date, ledger_sequence,
                          transaction_index, diagnostic_index)
    WHERE contract_id IS NOT NULL;
