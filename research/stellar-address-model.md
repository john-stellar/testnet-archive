# Stellar address identity

Classic account addresses (G) encode a 32-byte Ed25519 public key. Muxed
account addresses (M) encode that same key followed by an unsigned 64-bit ID;
zero is a valid ID, not an absence of multiplexing. Contract addresses (C)
encode a distinct 32-byte contract ID, even if its bytes equal an account key.
See the [Stellar address format](https://developers.stellar.org/docs/build/guides/transactions/pooled-accounts-muxed-accounts-memos#address-format).

Raw ledger XDR remains the source of truth. The local search index retains
separate canonical StrKey arrays for account, muxed account, and contract
references. An M reference contributes its underlying G reference as well
as its exact M address; querying a G address includes that activity, while
querying an M address matches only the exact ID and key. Missing
`muxed_account_addresses` in older indexes denotes unavailable metadata, not
proof that no muxed account was referenced. Regenerate old indexes to search M
addresses. No floating-point conversion of an ID is needed.

The PostgreSQL muxed-account activity tables preserve reset, ledger, and
transaction positions, the underlying account key, and the exact unsigned ID
as an integral NUMERIC value. Foreign keys require corresponding base-account
activity and ledger-level muxed activity. Existing G and C reference tables
retain their separate identity domains. The new tables are derived reference
indexes, not account state or balances. Population and backfill remain separate
ingestion work, as with the original activity indexes.

Protocol 30 muxed contract (W) addresses are a separate address kind and are
not modeled as muxed accounts by this change.
