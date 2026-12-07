# Recorded account balance and trustline changes

The optional account_balance_changes map in each search-index ledger
projects classic ACCOUNT and TRUSTLINE entries from recorded close metadata.
It retains original stream and change positions, processing transaction and
operation positions, and upgrade positions. Operation mutations are excluded
when the enclosing transaction failed; fee and other effective scopes remain.
The map includes native balances, issued-asset and liquidity-pool share
balances, trustline limits, and flags as recorded. Amounts retain exact
signed 64-bit base units as strings.

Prior images are paired only within the same stream and exact ledger key;
known unchanged balance/limit/flag updates are omitted. Missing prior images
remain unknown, not zero. Creation and removal show the absent side. Each
account has a count and at most 100 preview rows per ledger observation.
An empty map differs from an older index without the field.

The account detail page scopes the display by reset and exact G address.
Muxed references do not imply independent balance entries. Overlaps retain
source and artifact digest, and neither the index nor its previews establish
complete history, verified balances, or current state.
