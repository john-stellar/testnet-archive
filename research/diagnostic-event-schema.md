# Diagnostic event schema

The diagnostic-events PostgreSQL migration retains the complete XDR
`DiagnosticEvent` wrapper, including `inSuccessfulContractCall` and the
embedded `ContractEvent`. It is separate from committed contract-event
storage: diagnostic observations can describe unsuccessful execution and
can contain system, contract, or diagnostic event types.

The primary key is (reset date, ledger sequence, zero-based transaction
application index, zero-based diagnostic vector index). Preserve the original
vector order and use the transaction metadata's diagnostic vector for each
supported version; do not flatten distinct observations by hash, topics, or
payload. Missing diagnostic vectors produce no rows, not invented records.
The optional contract ID is raw 32-byte hash data, not a StrKey string;
an absent ID remains NULL. The transaction hash and contract ID indexes
support lookups while preserving reset-qualified identity.

Ledger and position values use bounded bigints. Event type retains the raw
nonnegative XDR discriminant, and diagnostic XDR is stored as bytea. The
database validates hash lengths, alignment, minimum wrapper size, and the
leading XDR boolean against the separately indexed metadata flag. The
future ingestion writer must decode the entire XDR with the matching protocol
schema, verify the event type and optional contract ID projections, validate
transaction position and hash against the containing transaction, and write
the rows within the verified ledger ingestion transaction. SQL does not
establish payload authenticity or complete XDR validation.

The transaction-envelope schema is being developed separately. This migration
uses its reset-qualified position convention without requiring a table that
may not yet exist; the cross-table foreign key must be added in a subsequent
integration migration after both schemas are available. No live ingestion,
public event counts, or diagnostic-data exposure is introduced by this change.

The PostgreSQL diagnostic-event CI job exercises the actual migration upgrade
and repeat run, round-trip XDR, optional contract IDs, failed-call retention,
event order, reset isolation, and invalid identities and payload constraints.
