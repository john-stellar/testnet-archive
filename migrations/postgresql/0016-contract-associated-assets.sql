-- Extend the canonical asset identity without rewriting applied migration 0005.
-- Contract-associated assets use the 32-byte contract ID, not the Wasm hash.
ALTER DOMAIN archive_asset_key DROP CONSTRAINT archive_asset_key_check;
ALTER DOMAIN archive_asset_key ADD CONSTRAINT archive_asset_key_check
    CHECK (VALUE = 'native'
        OR VALUE ~ '^credit:[A-Za-z0-9]{1,12}:[0-9a-f]{64}$'
        OR VALUE ~ '^pool:[0-9a-f]{64}$'
        OR VALUE ~ '^contract:[0-9a-f]{64}$');
