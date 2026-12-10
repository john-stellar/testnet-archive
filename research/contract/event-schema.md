# Archive contract events

The PostgreSQL migration defines `archive_contract_events` and
`archive_contract_event_topics`. Apply the ordered migrations with
`python tools/database/database_migrations.py`.

An event's natural identity is reset date, ledger sequence, zero-based
transaction application index (NULL for ledger-level events), event stream,
and zero-based event index within that stream. The [transaction event ordering projection](../event-order.md) assigns a stable
traversal order to operation and transaction events in the transaction stream,
including events in different stages. Diagnostic observations belong in the separately migrated `diagnostic_events`
table, including observations whose underlying type is contract or system.
Do not insert diagnostic copies into the committed event tables.
Identical XDR at distinct positions is not a duplicate; repeated ledger
sequences in different resets are independent.

Store exact committed ContractEvent XDR and its system (0) or contract (1)
event-type discriminant.
The optional 32-byte contract ID is the raw hash, not a StrKey string.
Store decoded topics as ordered, exact SCVal XDR values in the child table.
Topic lookup can use the SHA-256 expression index, followed by equality
comparison of the original bytes. Zero topics are valid. Insert the event
and all its topics in the same transaction.

The database enforces positional uniqueness, stream scope, committed event types,
unsigned bounds, byte alignment, and topic ownership. XDR decoding,
metadata consistency, contiguous event/topic ordering, and transaction or
ledger parent existence must be verified during ingestion. Transaction and
ledger tables are being developed separately, so this migration deliberately
does not refer to unmerged table definitions. Add parent foreign keys with a
forward migration once those schemas are finalized. This task provisions
schema only; it does not publish counts or claim any events have been imported.

## Lossless decoded values

Use `tools/soroban_values.py` to project retained SCVal XDR or read an
archived contract event's ordered topics and data. Integer arms (32, 64,
128, and 256 bits, signed and unsigned, plus timepoints and durations)
carry their SCVal discriminant and a canonical decimal **string**, never a
JSON number. For example, an unsigned 128-bit maximum is
`{"type":"SCV_U128","value":"340282366920938463463374607431768211455"}`.
Clients must use arbitrary-precision integer parsing rather than JavaScript
Number, floating-point SQL types, or signed 64-bit coercion.

Vectors and maps preserve order and recursively use the same representation,
including integer map keys. Other SCVal arms retain exact base64 XDR.
The original event and topic XDR remain authoritative; this read-time
projection does not rewrite data or claim that the archive contains events
that have not been imported. The existing ledger-ingestion CI workflow
exercises the integer boundaries, nested values, and event projection.
