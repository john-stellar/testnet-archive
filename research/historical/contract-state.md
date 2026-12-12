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

## Independent portable capture

Capture from the retained archive rather than querying another explorer:

```sh
python3 tools/contract/capture.py CONTRACT_ID --reset YYYY-MM-DD --archive-root /path/to/retained --out contract.zip
```

Alternatively repeat `--batch ARTIFACT MANIFEST` for a bounded explicit source set. The capture scans all supplied original batches in the chosen reset, verifies their manifest bytes, canonical XDR, sequences, and hash links across contiguous ranges, finds matching contract activity independently, and retains the original relevant exports and manifests. It saves full direct invocation argument XDR, committed event observations, deployment and executable observations, and any matching Wasm code whose original bytes are recorded in the scanned ledger metadata and match its ledger key hash. Missing executable bytes remain explicitly unavailable. Diagnostic observations remain separate in the search indexes.

The state snapshot is a replay of the latest contiguous supplied suffix. Missing ranges reset the replay baseline; only a suffix starting at ledger 2 is complete history. Unknown liveness stays unknown. The package records every scanned range and its source digests, as well as the subset of original batches included. The result is not independently pinned or a consensus proof, and a partial source set is not a complete reset. Browser archive size limits and configurable scan/replay byte limits fail closed without publishing an incomplete ZIP.

The old explorer-assisted capture is available only with the explicit `--stellar-expert` flag. Existing offline packages remain readable. No upstream connection is made by the retained capture mode. This CLI operates on retained files; continuous publication from ingestion requires a separately configured publisher.
