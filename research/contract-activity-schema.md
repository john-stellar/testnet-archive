# Contract activity indexes

The PostgreSQL migration follows the account and asset reference schemas.
A contract is identified by its 32-byte contract ID, not its encoded C-address,
Wasm hash, or account public key. Validate and decode addresses using their
typed StrKey or XDR representation; where a protocol supports muxed contracts,
normalize to the underlying contract ID rather than indexing the subaccount ID.
See [address conversions](https://developers.stellar.org/docs/build/guides/conversions/address-conversions#string-conversions)
and [contract ID derivation](https://developers.stellar.org/docs/learn/fundamentals/contract-development/contract-interactions/stellar-transaction#contract-id-derivation).

- `contract_ledger_activity` records one contract reference per reset and ledger.
- `contract_transaction_activity` records one contract reference per reset,
  ledger, and zero-based transaction application-order position. Each row must
  have a matching ledger reference.

Contract IDs and ledger numbers may recur across Testnet resets. Primary keys
deduplicate references without conflating resets or distinct transactions.
Contract-first B-tree indexes support descending history with a stable
transaction position tie-breaker. Primary keys support reverse lookup by
ledger or transaction; the additional ledger/contract index supports the
transaction-to-ledger foreign key.

Bind the decoded contract ID and reset date for a single-reset history query:

```sql
SELECT ledger_sequence, transaction_index
FROM contract_transaction_activity
WHERE contract_id = $1 AND reset_date = $2
ORDER BY ledger_sequence DESC, transaction_index DESC
LIMIT 100;
```

For the next page, use a strict tuple comparison against the last ledger and
transaction position. Include reset date in the tuple for cross-reset history.

These are references in validated archival XDR, not evidence that a contract
exists, was successfully invoked, emitted an event, or changed state. Typed
references may occur in invocation arguments, authorization, contract data,
or event metadata, including failed-transaction diagnostics if available.
Do not infer contract IDs from arbitrary hashes, account addresses, or
missing event emitters. Do not infer transaction position from envelope-list
order without verifying the mapping. Ledger-wide references may have no
transaction position. Record both reference tables atomically when importing
verified records.

This migration does not populate or backfill the indexes, modify the local
search exporter, or enable hosted history. Foreign keys to the separate
ledger and transaction record schemas, event indexing, and ingestion
integration remain separate tasks.
