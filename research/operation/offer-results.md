# Historical offer results

The optional transaction_operation_offers index map aligns with the original
submitted operation vector by unique processing hash and position. Only
ManageSellOffer, ManageBuyOffer, and CreatePassiveSellOffer receive rows.
The submitted ID, selling and buying assets, amount (buy amount for
ManageBuyOffer), and exact rational price are separate from the recorded
result. A zero ID is a create request; a nonzero ID and zero amount is
a delete request. Invalid submitted values are preserved, not validated as
network instructions.

The successful operation result's ManageOfferEffect distinguishes created,
updated, and deleted/no residual offer. A zero-ID creation can cross fully
and leave no residual offer. A deleted arm contains no residual entry; do
not invent its ID or claim that an existing offer was removed. Created
and updated arms include the resulting offer ID, remaining selling amount,
assets, and price. Claim atoms retain their original order and exact
sold/bought amounts from the recorded counterparty perspective. Legacy
seller keys, order-book sellers and offer IDs, and liquidity-pool IDs are
distinct. All signed 64-bit amounts and IDs remain decimal strings.

Ordinary and fee-bump inner operation results are aligned by hash, vector
length, and discriminator, including the inner hash for fee bumps.
A successful operation within a failed transaction is labeled rolled back;
its recorded claims are not committed trades. Missing or misaligned results
are unavailable, unlike an explicitly empty claim vector. Legacy indexes
without the optional projection remain browsable. This is a display of
archived result evidence, not a reconstruction of the full order book.

References: https://developers.stellar.org/docs/data/apis/horizon/api-reference/resources/operations/object/sell-offer
and https://stellar-sdk.readthedocs.io/en/latest/_modules/stellar_sdk/xdr/manage_offer_success_result.html.
