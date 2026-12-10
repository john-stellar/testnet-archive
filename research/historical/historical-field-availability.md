# Historical field availability

A missing field is not zero, false, an empty string, an empty vector, or an
assertion that an event did not occur. Preserve the original reset-qualified
XDR and project each historically variable field using an explicit state:

| State | Meaning | Value |
| --- | --- | --- |
| available | Decoded from the retained source, even when empty or zero | Required |
| unavailable | Required historical source is not retained or accessible | None |
| unsupported | The source metadata format does not expose the field, or the projection does not support its known variant | None |
| not_applicable | The field is defined, but does not apply to this particular record | None |

Use the actual XDR discriminant and relevant protocol semantics rather than
the reset date to determine field support. A malformed record, an unexpected
decoder failure, or a database error must fail explicitly; none is evidence
that a field is absent. Do not infer an unavailable field from contemporary
network state. An empty result set is distinct from an unavailable field.

`tools/historical/historical_fields.py` defines the typed Python projection contract and
demonstrates it with the recorded eviction-key vector. The
`read_eviction_keys(connection, reset_date, ledger_sequence)` reader uses
the existing raw PostgreSQL ledger store, distinguishing missing ledgers,
LedgerCloseMeta v0 (no eviction-key vector), and v1/v2 with an available
vector. Preserve individual key XDR bytes in source order. This projection
describes the recorded vector, not all possible evictions or a complete
state history. No database migration or backfill is necessary for this
read-only projection.

Future normalized writers should persist a non-null state alongside a
nullable typed value, enforcing that a value exists exactly when the state
is available. API projections should emit both state and value (JSON null
for nonavailable states) rather than omit the state or substitute a default.
Use the same distinction for query aggregates: exclude unknown values and
report incomplete coverage rather than treating them as zero.

The pinned Stellar SDK exposes the eviction vector in its
[LedgerCloseMeta v1](https://stellar-sdk.readthedocs.io/en/latest/_modules/stellar_sdk/xdr/ledger_close_meta_v1.html)
and [v2](https://stellar-sdk.readthedocs.io/en/latest/_modules/stellar_sdk/xdr/ledger_close_meta_v2.html)
types. The archive integrity CI already discovers the new unit tests.
