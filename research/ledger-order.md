# Transaction and operation ordering

Use the reset date and ledger sequence as the parent identity. Transaction
positions are zero-based indexes in the ledger close metadata's transaction
processing vector, not the serialized transaction set. Join each processing
result to exactly one envelope using its network-qualified signature-payload
hash. For fee-bump transactions, use the outer hash and the inner envelope's
operation vector. Operation positions are zero-based indexes within that
vector, including submitted operations without recorded results. Do not
renumber after filtering failed transactions, operations, or event types.

`tools/ledger_order.py` implements this projection for LedgerCloseMeta v0, v1,
and v2, including generalized transaction sets with parallel phases.
`read_ordered_transactions(connection, reset_date, ledger_sequence)` decodes
the retained raw ledger from PostgreSQL and returns the ordered transaction
and operation records, or None if the ledger is missing. No extra writes or
new migrations are required: raw ingestion already retains the exact XDR.
The normalized transaction and operation writers should consume these indexes
and use explicit ORDER BY transaction_index, operation_index (with the
reset-qualified ledger predicate) for subsequent relational reads.

The processing vector is the recorded canonical application position, not a
wall-clock completion order for parallel Soroban execution. Hash matching
checks internal correspondence, not consensus authenticity. Missing,
duplicate, or unmatched results/envelopes fail rather than producing partial
or guessed ordering. Operation results and effects are separate projections.

See https://developers.stellar.org/docs/learn/fundamentals/transactions/transaction-lifecycle#8-transaction-apply-order-is-determined-validator-network.
