# Individual ledger record verification

After collection, independently check a local Galexie batch against the expected first and last ledger sequences from its reset-specific object key:

```sh
python3 -m pip install -r requirements.txt
python3 tools/verify_ledger_records.py batch.xdr.zst 2 63
```

The command exits nonzero for an incorrect batch header, missing or repeated records, out-of-range or out-of-order sequences, malformed XDR, extra records, trailing bytes, or an invalid Zstandard frame. It decodes each complete LedgerCloseMeta with the Stellar Python SDK and checks that the encoded record round-trips exactly. It fails closed at the first corruption instead of guessing record boundaries. The verifier holds the decompressed batch in memory (128 MiB default decoded limit; adjust with `--max-decoded-bytes` if appropriate). The collector and default byte-level audit do not automatically run this check. Run `python3 tools/testnet_archive.py audit ./backups --verify-sequences` to apply the same record verifier to all saved manifests, with bounded temporary-file decompression. A passing check does not authenticate the source, verify ledger-header hashes or hash-chain continuity, or prove consensus. Run separately for each batch and reset.

Format reference: https://developers.stellar.org/docs/data/indexers/build-your-own/galexie/data-lake-format#file-contents
