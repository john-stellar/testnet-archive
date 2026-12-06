-- Canonical classic Stellar asset references, including liquidity-pool shares.
-- C collation keeps asset codes case-sensitive and byte-ordered.
CREATE DOMAIN archive_asset_key AS TEXT COLLATE "C"
    CHECK (VALUE = 'native'
        OR VALUE ~ '^credit:[A-Za-z0-9]{1,12}:[0-9a-f]{64}$'
        OR VALUE ~ '^pool:[0-9a-f]{64}$');

CREATE TABLE asset_ledger_activity (
    reset_date DATE NOT NULL CHECK (reset_date BETWEEN DATE '0001-01-01' AND DATE '9999-12-31'),
    ledger_sequence BIGINT NOT NULL CHECK (ledger_sequence BETWEEN 2 AND 4294967295),
    asset_key archive_asset_key NOT NULL,
    PRIMARY KEY (reset_date, ledger_sequence, asset_key)
);

CREATE INDEX asset_ledger_activity_history_idx
    ON asset_ledger_activity (asset_key, reset_date DESC, ledger_sequence DESC);

CREATE TABLE asset_transaction_activity (
    reset_date DATE NOT NULL,
    ledger_sequence BIGINT NOT NULL,
    transaction_index BIGINT NOT NULL CHECK (transaction_index BETWEEN 0 AND 4294967295),
    asset_key archive_asset_key NOT NULL,
    PRIMARY KEY (reset_date, ledger_sequence, transaction_index, asset_key),
    FOREIGN KEY (reset_date, ledger_sequence, asset_key)
        REFERENCES asset_ledger_activity (reset_date, ledger_sequence, asset_key)
        ON DELETE RESTRICT
);

CREATE INDEX asset_transaction_activity_history_idx
    ON asset_transaction_activity
        (asset_key, reset_date DESC, ledger_sequence DESC, transaction_index DESC);
CREATE INDEX asset_transaction_activity_ledger_idx
    ON asset_transaction_activity (reset_date, ledger_sequence, asset_key);
