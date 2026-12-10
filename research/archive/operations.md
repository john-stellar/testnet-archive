# Archive operation schema

The PostgreSQL migration ending in `-archive-operations.sql` adds
`archive_operations` and `archive_operation_results` to the version-controlled
schema. Run the existing migration runner; do not modify applied migrations.

The operation primary key consists of reset date, ledger sequence, zero-based
transaction application position within the ledger, and zero-based operation
position within that transaction. Testnet resets reuse ledger numbers; the
reset date is part of every key and every result join. The transaction hash
is stored as 32 raw bytes and indexed within each reset for explorer lookup.
It is not the primary key: the same transaction hash may appear in separate
observations. The operation-type discriminant is indexed for filtering.

Preserve canonical serialized Operation XDR and its integer type
discriminant. Store an OperationResult only when the archived transaction
actually supplies one, using the matching position and signed top-level
result discriminant. A missing result is represented by no result row,
not a fabricated success or failure. This also accommodates transactions
whose execution never reached their operations. Fee-bump transactions use
the inner transaction's operation positions and the outer archived
transaction's identity. Result rows reference operations through a composite
foreign key; no cascade deletion is enabled.

The SQL constraints reject invalid ledger bounds, negative positions,
incorrect hash lengths, empty or unaligned XDR, duplicate positions, and
orphan results. They do not decode XDR or establish consensus authenticity:
ingestion must verify XDR and validate position, hash, and discriminant
consistency against the parent transaction before inserting rows. Insert
operations and available results in the same transaction. A normalized
transaction table does not yet exist in the migration baseline; the locator
is designed to support a future composite foreign key when that table is
introduced. This migration does not populate or change the raw-ledger
ingestion tables, or grant additional runtime privileges.

The existing PostgreSQL migration CI exercises the real tables, reset
isolation, ordered lookup, nullable result presence, foreign keys, invalid
rows, and transaction rollback using synthetic values.
