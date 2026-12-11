# Historical contract data reconstruction

`tools/contract/state.py` provides a read-only historical projection over
retained PostgreSQL ledger-close metadata. Call
`read_contract_state(connection, reset_date, contract, ledger_sequence)`
with a canonical C address and the desired closing ledger. The optional
`first_ledger` parameter bounds the replay to a later starting ledger; this
produces an explicitly partial history, even when no keys were observed.

For a partial result that should improve as imports fill gaps, pass
`first_ledger=None`. Each call selects the longest contiguous retained range
ending at the requested closing ledger, within that reset, and replays it
from scratch. If the closing ledger is absent, the result is unavailable.
As intervening ledgers arrive, the selected range expands backward; it can
become complete when it reaches ledger 2. New records beyond the requested
close, and records from other resets, do not affect the result. Invalid
metadata or a mismatched hash chain still fails closed. No state is cached
or persisted, and fixed-range calls retain their existing semantics.

The replay requires consecutive reset-qualified records, matching header
hashes and previous-ledger links, and uniquely matched transaction processing.
It preserves exact LedgerKey and LedgerEntry XDR, including storage durability
and the contract instance entry. It applies recorded creations, updates,
removals, and restorations, ignores prior-state images and rolled-back
operation changes, and accounts for separately recorded TTL changes and
eviction keys. TTL identity is SHA-256 of the canonical LedgerKey XDR.
The live-until ledger is inclusive. A value with expired TTL is a last
recorded value, not proof that it remains in the hot archive or can be
restored. Unknown TTL does not imply live storage.

The result uses the existing historical-field availability contract:
missing records make the requested range unavailable, while Soroban-era v0
metadata (no eviction vector) and ambiguous simultaneous eviction/mutation
are unsupported. Invalid records and mismatched links raise errors.
`complete_history` means the contiguous replay began at ledger 2, and
`live_state_complete` additionally requires known liveness for every retained
entry. A partial result never establishes absence of an unobserved key.

This reconstructs contract-owned data, including the instance's recorded
value, not executable WASM state, contract code, a consensus proof, or an
independent snapshot of the hot archive. The reader does not write tables,
backfill history, query current RPC, or publish a hosted endpoint. Operators
should bound expensive scans when only a partial history is needed.
The existing Archive integrity workflow discovers the serialized-XDR replay
regression tests.
