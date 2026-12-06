# Asset activity indexes

The PostgreSQL migration adds derived asset references, following the account
activity schema. Each reference is qualified by Testnet reset and ledger
sequence. Transaction references also retain the zero-based application-order
transaction position, and require the corresponding ledger reference.

The canonical `archive_asset_key` domain distinguishes:

- `native`: XLM, with no issuer.
- `credit:<code>:<issuer>`: a case-sensitive 1–12 character ASCII alphanumeric
  asset code and the issuer's 32-byte Ed25519 public key as 64 lowercase hex
  digits. Decode the G-address and strip only the XDR code's trailing zero
  padding; validate its discriminant and canonical code width before insertion.
- `pool:<id>`: a liquidity-pool share, using the 32-byte pool ID as 64
  lowercase hex digits. It is distinct from the reserve assets.
- `contract:<id>`: a contract-associated asset, using its 32-byte contract ID
  as 64 lowercase hex digits (decode the C-address, not the Wasm hash).
  This namespace is distinct from all classic asset and pool keys, even
  when their underlying bytes coincide. The existing reset qualifier applies
  to contract-associated references as well.

An issued asset named XLM is not the native asset. Equal codes from different
issuers, codes with different case, and equal asset keys across resets remain
distinct where appropriate. See the
[Stellar asset code rules](https://developers.stellar.org/docs/tokens/control-asset-access#naming-an-asset).

The primary keys deduplicate references and support ledger/transaction lookup.
Asset-first B-tree indexes support chronological history, including a stable
transaction-order tie-breaker. For a single reset, bind the canonical asset
key and reset date:

```sql
SELECT ledger_sequence, transaction_index
FROM asset_transaction_activity
WHERE asset_key = $1 AND reset_date = $2
ORDER BY ledger_sequence DESC, transaction_index DESC
LIMIT 100;
```

Continue with a strict tuple comparison against the last ledger and
transaction position; include reset date for cross-reset pagination.

These are typed asset references, not balance snapshots, transfer records,
volume, or proof of successful execution. Ledger-wide references need not
belong to a transaction. The importer must validate XDR types, asset
normalization, and transaction ordering, then write both tables atomically.
Do not guess assets from arbitrary bytes or infer that a contract is a
Stellar Asset Contract from an address alone. Use a contract-associated asset
key only when decoded evidence establishes an asset or token association;
general contract activity belongs in the contract indexes. A verified Stellar
Asset Contract mapping may also produce a reference to its underlying
classic asset (including native XLM). The two references are not aliases
and must not be summed as independent balances. The additive domain migration
preserves the existing keys, foreign keys, and indexes without changing the
checksum of migration 0005.

This migration does not populate or backfill the indexes, change the local
search export, or enable hosted asset history. Foreign keys to separate
ledger and transaction record schemas remain future integration work.
