# Historical account state

Use `tools/account/account_state.py` to reconstruct classic account-owned ledger
entries at a specific ledger close within one Testnet reset. The result
contains exact, canonical LedgerEntry XDR for the account (including balance,
sequence, thresholds, signers, and flags), its trustlines, offers, and data
entries. It does not represent claimable balances, liquidity pools, contract
storage, or the state of other accounts.

Call `read_account_state(connection, reset_date, account_id, first_ledger,
target_ledger, baseline=baseline)` with the raw 32-byte Ed25519 account ID
and a PostgreSQL archive connection. The baseline is optional. Supply an
`AccountBaseline` only when an independently trusted source establishes the
complete account-owned state (including known absence, represented by an
empty tuple) at the close immediately before the requested range. Include
its reset, account, sequence, 32-byte ledger hash, exact LedgerEntry XDR,
and provenance. The caller is responsible for authenticating the baseline.

Without a baseline, reconstruction starts only at an observed account
creation, with no earlier relevant mutations in the requested range.
An arbitrary state observation or an update is not sufficient to establish
all account-owned entries. A missing prefix alone does not prove absence.

The reader requires every ledger through the target, checks canonical
metadata, sequence, stored protocol, header hashes, adjacent hash links,
and transaction-envelope correspondence. Replay respects fee, transaction,
post-application fee, and upgrade phases; failed operation vectors do not
represent committed writes. Prior-state images are checked rather than
treated as writes. Missing history, conflicting state images, and unsupported
changes fail closed with `AccountStateUnavailable`. A successful result
distinguishes known deletion from unknown state and records its anchor and
target ledger hash. Header continuity checks are not independent proof of
metadata authenticity; use trusted archival evidence for the input records.

This is a private read-only reconstruction API, not a hosted account-state
endpoint. Existing ingestion and normalized activity tables are unchanged.
The existing Archive integrity CI discovers the offline regression tests.
