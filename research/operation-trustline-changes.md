# Historical trustline and authorization changes

The optional transaction_operation_trustlines projection aligns with the
original operation vector and unique processing hash. It displays submitted
ChangeTrust, AllowTrust, and SetTrustLineFlags intent, including exact
signed limit values, asset code bytes and issuer, trustor, effective source,
authorization value, and set/clear flag masks. ChangeTrust liquidity-pool
parameters are hashed to their canonical pool ID. A zero limit requests
removal; it does not establish that a trustline existed or was removed.

Recorded results are matched using the original operation positions and
types, including the fee-bump inner hash. Only successful operations within
successful transactions have committed mutation previews. These use the
operation-local ledger change vector, not transaction-level state or a
neighboring operation. Creation, update, removal, and restoration retain
their original change positions. Prior-state images supply the observed
previous limit and flags; missing images are explicitly unknown. The
preview is bounded at 100 rows, retaining the count. An empty recorded
vector differs from missing or misaligned metadata. No trustline history
is inferred for older indexes without this optional projection.

The flag display preserves unknown bits and distinguishes full authorization,
authorization to maintain liabilities, and clawback-enabled trustlines.
Authorization requests are not treated as resulting flags. This projection
does not reconstruct issuer-wide settings or all balance changes on the network.

References:
- https://developers.stellar.org/docs/learn/fundamentals/transactions/list-of-operations
- https://developers.stellar.org/docs/tokens/control-asset-access
