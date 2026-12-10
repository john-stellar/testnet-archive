# Transaction event ordering

The ordered ledger projection in `tools/ledger/ledger_order.py` now also returns
committed and diagnostic events for each transaction. The event helper accepts
TransactionMeta v0 through v4. Older metadata and missing Soroban metadata
produce empty streams; unsupported versions fail explicitly.

For v3, preserve the Soroban event vector order. For v4, traverse transaction
events at stage 0 (before all transactions), then operation event vectors in
operation order, then stage 1 (after this transaction), then stage 2 (after all
transactions). Preserve relative vector order within each stage, and retain the
original vector index, stage, and operation index when applicable. This is a
transaction-local projection, not a claim about global wall-clock chronology.

Assign zero-based contiguous committed event indexes independently for every
transaction. Diagnostic observations retain their own zero-based vector
indexes and complete DiagnosticEvent XDR, including unsuccessful calls.
Do not deduplicate equal payloads or merge the two streams. The existing
reset-qualified ledger and transaction positions are the parent identity.
When normalized rows are written, use the committed index as event_index and
the diagnostic index as diagnostic_index. Query with explicit ORDER BY on
those indexes within the parent identity; never sort by generated row ID.

No new migration or live normalized writer is introduced. The projection
reads retained XDR through the existing reset-qualified ledger reader.

See [Stellar event metadata](https://developers.stellar.org/docs/learn/fundamentals/stellar-data-structures/events).
