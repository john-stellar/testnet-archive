# Individual ledger record verification

After collection, independently check a local Galexie batch against the expected first and last ledger sequences from its reset-specific object key:

```sh
python3 -m pip install -r requirements.txt
python3 tools/verify/verify_ledger_records.py batch.xdr.zst 2 63
```

The command exits nonzero for an incorrect batch header, missing or repeated records, out-of-range or out-of-order sequences, malformed XDR, extra records, trailing bytes, or an invalid Zstandard frame. It decodes each complete LedgerCloseMeta with the Stellar Python SDK and checks that the encoded record round-trips exactly. It fails closed at the first corruption instead of guessing record boundaries. The verifier holds the decompressed batch in memory (128 MiB default decoded limit; adjust with `--max-decoded-bytes` if appropriate). The collector and default byte-level audit do not automatically run this check. Run `python3 tools/testnet/testnet_archive.py audit ./backups --verify-sequences` to apply the same record verifier to all saved manifests, with bounded temporary-file decompression. A passing check does not authenticate the source, verify ledger-header hashes or hash-chain continuity, or prove consensus. Run separately for each batch and reset.

Format reference: https://developers.stellar.org/docs/data/indexers/build-your-own/galexie/data-lake-format#file-contents

## Verify previous-ledger hash continuity

```sh
python3 tools/testnet/testnet_archive.py audit ./backups --verify-hash-chain
```

This opt-in audit also validates each decoded ledger header's SHA-256 digest and checks its previous-ledger hash against the preceding verified ledger within the same batch. It compares the final verified hash of each batch to the first header's previous-ledger hash in the next batch, in ascending sequence order, separately for each reset. The `hash_continuity` report distinguishes matched adjacent boundaries, mismatches, missing ranges (gaps), and overlapping batch ranges. Gaps are not hash matches; overlapping ranges are rejected as ambiguous rather than silently choosing one copy. A mismatch, overlap, or failed batch makes the audit exit nonzero. Failed batches do not participate in boundary comparisons. A reset with only one passing batch has no cross-batch links to verify. Coverage describes individually verified batches, not a claim that the entire reset is continuous. Even a completely linked chain does not prove consensus authenticity without an independently trusted checkpoint.
