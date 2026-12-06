-- Preserve each original LedgerEntryChanges vector and its ordered union arms.
CREATE TABLE ledger_entry_change_streams (
    reset_date DATE NOT NULL CHECK (
        reset_date BETWEEN DATE '0001-01-01' AND DATE '9999-12-31'
    ),
    ledger_sequence BIGINT NOT NULL CHECK (ledger_sequence BETWEEN 2 AND 4294967295),
    stream_index BIGINT NOT NULL CHECK (stream_index BETWEEN 0 AND 4294967295),
    scope TEXT NOT NULL CHECK (scope IN (
        'fee_processing', 'transaction_before', 'operation',
        'transaction_after', 'post_transaction_fee_processing', 'upgrade'
    )),
    transaction_index BIGINT CHECK (transaction_index BETWEEN 0 AND 4294967295),
    operation_index BIGINT CHECK (operation_index BETWEEN 0 AND 4294967295),
    upgrade_index BIGINT CHECK (upgrade_index BETWEEN 0 AND 4294967295),
    PRIMARY KEY (reset_date, ledger_sequence, stream_index),
    UNIQUE NULLS NOT DISTINCT (
        reset_date, ledger_sequence, scope, transaction_index, operation_index, upgrade_index
    ),
    CHECK (
        (scope = 'upgrade' AND transaction_index IS NULL
            AND operation_index IS NULL AND upgrade_index IS NOT NULL)
        OR
        (scope = 'operation' AND transaction_index IS NOT NULL
            AND operation_index IS NOT NULL AND upgrade_index IS NULL)
        OR
        (scope IN ('fee_processing', 'transaction_before', 'transaction_after',
                   'post_transaction_fee_processing')
            AND transaction_index IS NOT NULL AND operation_index IS NULL
            AND upgrade_index IS NULL)
    )
);

CREATE TABLE ledger_entry_changes (
    reset_date DATE NOT NULL,
    ledger_sequence BIGINT NOT NULL,
    stream_index BIGINT NOT NULL,
    change_index BIGINT NOT NULL CHECK (change_index BETWEEN 0 AND 4294967295),
    change_type INTEGER NOT NULL CHECK (change_type BETWEEN 0 AND 4),
    ledger_key_xdr BYTEA NOT NULL CHECK (
        octet_length(ledger_key_xdr) >= 4 AND octet_length(ledger_key_xdr) % 4 = 0
    ),
    ledger_key_sha256 BYTEA GENERATED ALWAYS AS (sha256(ledger_key_xdr)) STORED,
    change_xdr BYTEA NOT NULL CHECK (
        octet_length(change_xdr) >= 8 AND octet_length(change_xdr) % 4 = 0
        AND substring(change_xdr FROM 1 FOR 4) = int4send(change_type)
    ),
    PRIMARY KEY (reset_date, ledger_sequence, stream_index, change_index),
    FOREIGN KEY (reset_date, ledger_sequence, stream_index)
        REFERENCES ledger_entry_change_streams (reset_date, ledger_sequence, stream_index)
        ON DELETE RESTRICT,
    -- LEDGER_ENTRY_REMOVED carries the LedgerKey itself, not a LedgerEntry.
    CHECK (change_type <> 2 OR substring(change_xdr FROM 5) = ledger_key_xdr)
);

-- Hash the canonical key to avoid B-tree size limits on variable-length keys.
-- Compare exact key bytes as well when looking up an entry.
CREATE INDEX ledger_entry_changes_key_history_idx
    ON ledger_entry_changes (reset_date, ledger_key_sha256, ledger_sequence,
                             stream_index, change_index);
