# Effective state changes versus attempted operations

Submitted operation XDR is intent, not evidence of a ledger mutation.
Keep every submitted position in `archive_operations`, including failed
transactions and operations for which no result exists. An operation
result alone is not proof of a committed effect: successful earlier
operations can be rolled back when another operation fails.

The private normalized read projections in `tools/ledger/ledger_effects.py`
accept a reset date and ledger sequence:

- `read_operation_attempts` returns all submitted operation positions and
  optional exact operation result XDR, together with the enclosing
  transaction's success status. Missing or insufficient transaction
  results produce an unknown status, not a fabricated outcome.
- `read_effective_changes` returns actual mutation arms (created,
  updated, removed, restored) from the recorded ledger-entry change
  streams. Prior-state observations are not writes. An operation-scope
  mutation is included only when the enclosing transaction succeeded,
  including successful fee-bump transactions. Fees, transaction-before
  and transaction-after changes, post-transaction fee processing, and
  upgrades are independent of operation success; preserve mutations
  recorded in those scopes even when a transaction fails.

Both projections preserve original positions, scope, exact stored XDR,
and reset isolation. A successful operation may have no ledger-entry
mutation; an absent result or mutation does not prove a failed operation.
This is a history of recorded mutations, not a net-change calculation
or a claim about execution ordering across metadata scopes.

The projections assume the normalized records have been populated from
validated canonical XDR, as required by the
[transaction schema](../transaction-schema.md) and
[ledger-entry change schema](ledger-entry-change-schema.md).
They do not validate full XDR, decode or populate the raw archive, or
grant API privileges. Incomplete normalized records are not evidence of
absence; operation-scope changes without confirmed success remain
available in the raw change tables for investigation.

PostgreSQL ledger-entry change CI covers failed, unexecuted, successful,
and fee-bump transactions, fee and upgrade effects, state observations,
missing results, and reset isolation.

Protocol context: [Operations and transactions](https://developers.stellar.org/docs/learn/fundamentals/transactions/operations-and-transactions).
