# Transaction envelope and result tables

The PostgreSQL migration adds `transaction_envelopes` and `transaction_results`.
The primary key is the reset date, ledger sequence, and zero-based transaction
application index (not transaction-set serialization order). The reset date is
required because Testnet history can repeat ledger sequences and transaction
hashes across resets. Hashes are stored as exactly 32 raw bytes, indexed for
lookup across resets, and unique only within a reset-qualified ledger.

Retain the complete canonical `TransactionEnvelope` and `TransactionResult`
XDR bytes (not base64 or JSON). A fee-bump envelope retains its inner envelope
as encoded, and the hash is the outer transaction hash from the result pair.
Store successful and failed applied transactions alike. Results share the
envelope identity through a foreign key; an orphan result or duplicate
identity cannot be inserted. SQL checks the byte lengths and identity bounds,
not the validity of XDR or its cryptographic hash.

The future decoder must associate the envelope with its result by transaction
hash, not by the transaction-set vector position, validate the XDR, and write
both records inside the same transaction. A standalone envelope is allowed
during staging; do not publish it as a completed transaction until its result
is present. The separate ledger schema is not yet on the base branch; the
reset-qualified ledger foreign key must be added when that schema is
integrated. Operation tables, metadata, and ingestion changes are out of
scope for this migration.

Run the existing migration command before enabling database writers. CI uses
a disposable PostgreSQL database to test migration replay, upgrades, reset
isolation, byte preservation, constraints, and rollback.
