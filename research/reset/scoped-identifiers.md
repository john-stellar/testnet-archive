# Reset-scoped historical identifiers

Testnet resets reuse the network passphrase and ledger sequences. A transaction
hash or account public key alone is not the identity of a historical occurrence.
Preserve the reset date with each occurrence, including repeated hashes and
account addresses. Within a reset, retain the ledger sequence and transaction
application position where available; do not infer transaction uniqueness from
a hash alone across the archive.

The local search API accepts an optional validated reset date as its third
argument. The search and transaction pages expose this filter. Empty scope
means an intentional search of all loaded resets, with the reset retained in
each result. A selected reset with no loaded indexes is distinct from a
searched reset with no matching records. Account search returns typed ledger
references, not balances or complete account history.

The existing PostgreSQL account activity keys include reset date; account
history queries must bind it alongside the canonical public key. The separately
developed transaction envelope schema likewise uses a reset-qualified
application-order identity. Hash lookups must bind both reset date and hash;
multiple matching occurrences within a reset must retain their ledger and
position. Do not join activity to transactions on a bare hash or ledger sequence.
No new hosted ingestion or normalized transaction schema is introduced here.
