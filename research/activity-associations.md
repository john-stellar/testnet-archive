# Generate archive activity associations

`tools/activity_associations.py` projects decoded ledger-close metadata into
reset-qualified ledger references and transaction references in verified
application order. Use `generate_activity(record, reset_date)` in the
processing pipeline or `read_activity(connection, reset_date, sequence)`
to regenerate from the retained, validated `ingested_ledgers` XDR.

The immutable, sorted reference sets deduplicate per parent while keeping
account public keys, exact unsigned muxed account IDs, canonical asset keys,
and contract IDs separate. Ledger-wide references include transaction
references and typed ledger-level metadata, excluding consensus header
signers. The transaction projection joins envelopes to processing metadata
by transaction hash, not transaction-set position. Failed submissions and
diagnostics still contribute references, not successful effects.

Asset keys distinguish native, case-sensitive issued assets and issuer,
pool-share IDs (including typed pool parameters in change-trust operations),
and contract-associated assets with explicit asset-preimage evidence.
Arbitrary contract invocations or token-like event symbols do not establish
asset identity. Malformed asset codes have no canonical key; no opaque hash
or arbitrary string is treated as an address. The projection does not infer
asset codes from contextual legacy AllowTrust fields or arbitrary token
contract state.

The generated sets match the identity columns described in the account,
asset, contract, and muxed-account activity migrations. The ledger ingestion
writer can now publish account, muxed-account, and contract references
incrementally with the source transaction, or catch up from retained XDR; see
[transactional ingestion](transactional-ingestion.md#incremental-account-and-contract-activity).
Asset persistence and publishing hosted search coverage remain separate work.
Existing search exports and standalone raw ingestion behavior are unchanged.

The PostgreSQL ledger-ingestion CI workflow exercises serialized XDR,
identity separation, reset isolation, failed diagnostics, duplicate
references, and legacy/generalized transaction-set ordering.
