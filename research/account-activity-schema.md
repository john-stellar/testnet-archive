# Account activity indexes

The PostgreSQL migration adds two derived reference tables. An account is
identified by its 32-byte Ed25519 public key, not its StrKey text or muxed
subaccount ID. The same key and ledger sequence can occur in multiple Testnet
resets; every activity row retains the reset date.

- `account_ledger_activity` records one account reference per ledger.
- `account_transaction_activity` records one account reference per transaction
  at its zero-based application-order position. Every transaction reference
  must have a corresponding ledger reference.

The account-first B-tree indexes support reset-scoped and cross-reset history
in descending ledger order, with transaction position as a stable tie-breaker.
The primary keys also support retrieving the accounts referenced by a specific
ledger or transaction. The additional ledger/account index supports the
transaction-to-ledger foreign key.

For example, supply a decoded 32-byte account key and a reset date as bound
parameters:

```sql
SELECT ledger_sequence, transaction_index
FROM account_transaction_activity
WHERE account_id = $1 AND reset_date = $2
ORDER BY ledger_sequence DESC, transaction_index DESC
LIMIT 100;
```

Continue pagination with a strict tuple comparison against the last returned
ledger sequence and transaction position. Cross-reset pagination must include
the reset date in that tuple.

These tables index typed account references in verified archival XDR, not
account existence, balances, successful operations, or proof that the account
authorized a transaction. Ledger-wide references may have no transaction
position. Never infer a reference from arbitrary 32-byte values or associate
transaction results with envelope-list order without verifying the mapping.
Populate both tables in the same ingestion transaction from validated records;
the existing local search exporter and PostgreSQL ingestion worker are not
changed by this schema migration. No historical data is backfilled, and hosted
account history remains unavailable until ingestion and publication are wired.
Foreign keys to the separately developed ledger and transaction record tables
are deferred until those schemas are present.
