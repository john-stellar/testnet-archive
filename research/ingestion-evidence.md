# Independent evidence during batch ingestion

The PostgreSQL ingestion command accepts optional independent evidence:

```sh
python tools/ledger/ledger_ingestion.py --artifact PATH --manifest PATH \
  --pin-catalog TRUSTED_CATALOG --pin-catalog-sha256 TRUSTED_CATALOG_DIGEST \
  --checkpoint-reset YYYY-MM-DD --checkpoint-ledger NUMBER --checkpoint-hash TRUSTED_HASH
```

Supply both catalog arguments, all three checkpoint arguments, either group,
or neither. The catalog format and independent trust channel are described
in [independent archive digests](independent-archive-digests.md).
The catalog is authenticated before using its exact reset/object entry; the
staged compressed bytes and exact manifest are then checked against its pins.

The checkpoint verifier runs on the same private staged batch if the supplied
anchor is within its reset and ledger range. Its authenticated interval starts
at the first ledger of that batch and ends at the checkpoint, even when
the batch extends beyond it. To anchor across multiple batches, run the
existing [checkpoint verifier](checkpoint-verification.md) separately with
the ordered manifests. This per-batch check does not claim that earlier
batches are anchored or that transaction metadata is authenticated.

A successful ingestion response has an independent_verification object
with separate statuses: pinned-byte-match, anchored-headers, or unavailable
for the applicable method. Missing evidence is never a passing observation.
Malformed supplied evidence or an applicable mismatch aborts before database
publication; a correct retry is allowed. The result is returned to the
caller, not automatically persisted as normalized verification observations
or published as archive coverage. No real historical pin is assumed or
generated from the same batch. CI uses synthetic evidence and a disposable
database.
