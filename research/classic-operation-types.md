# Classic operation type decoding

The operation explorer uses the canonical XDR OperationType name already
decoded from each submitted envelope, including legacy and fee-bump inner
envelopes. The operation's original position and type remain unchanged.
The optional search-index ledger field protocol_version is the exact
uint32 ledgerVersion from the closing header of each LedgerCloseMeta arm.
Older indexes remain usable; their protocol context is unknown.

The type catalog covers classic discriminants 0–23, with baseline types
(including the modern names for the original path payment and offer types),
ManageData (2), BumpSequence (10), ManageBuyOffer (11),
PathPaymentStrictSend (12), claimable balances and sponsorship (14),
clawback and trustline flags (17), and liquidity pool operations (18).
Inflation is retained as a decodable submitted type even from protocol 12
onward, when the operation was disabled. Soroban discriminants 24–26 are
explicitly distinguished. The original type is still used for filtering.

When the installed SDK decodes an operation outside the catalog (codes
0–26), the optional transaction_operation_raw map retains an aligned
vector of nulls for recognized types and objects containing the signed
integer type_code and full canonical operation_xdr (Base64). The raw
representation includes the optional operation source and the entire body.
The browser validates Base64 and the embedded discriminator, without
interpreting the unknown union arm or claiming that it executed. Expand
the operation’s protocol context to view the full bytes. Older indexes
may omit this field. Known operations are not duplicated in the raw vector;
the full submitted transaction envelope is already indexed separately.
An SDK unable to decode a new XDR union arm cannot safely locate later
operations in an unframed vector. Preserve the original archived export
and regenerate the index with a compatible SDK rather than guessing
operation boundaries or inventing a representation.

The closing header can include a protocol upgrade applied after transaction
execution. Introduction and retirement comparisons describe that recorded
header, not the exact execution-time protocol or operation validity.
Neither a recognized type nor a submitted operation establishes a successful
result, committed effects, or a valid payload. No current network request,
reset-date assumption, or guessed protocol is required.

References:
- https://developers.stellar.org/docs/learn/fundamentals/transactions/list-of-operations
- https://developers.stellar.org/docs/learn/fundamentals/transactions/operations-and-transactions
- https://developers.stellar.org/docs/learn/fundamentals/stellar-data-structures/ledgers
- https://developers.stellar.org/docs/learn/fundamentals/transactions/transaction-lifecycle

The existing archive integrity Python and Node suites and browser regression
workflow discover the new and updated tests.
