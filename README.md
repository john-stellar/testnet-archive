# Stellar Testnet archive

An offline, standard-library Python utility for recording and checking the provenance of saved Stellar Testnet ledger exports. This repository does not yet collect or host ledger backups.

## Record and verify an export

Use Python 3.10 or newer. First obtain an export from a verified reset-specific source. Stellar's [public Galexie data lake](https://developers.stellar.org/docs/data/indexers/build-your-own/galexie/data-lake-format#the-public-stellar-data-lake) separates Testnet history by reset date.

```sh
python3 tools/testnet_backref.py capture batch.xdr.zst \
  --reset-date YYYY-MM-DD \
  --source-uri 's3://bucket/reset-date/partition/batch.xdr.zst' \
  --first-ledger 2 --last-ledger 63 --out batch.backref.json
```

Replace the example values with the actual reset, object key, and ledger range. Save the two printed SHA-256 values independently of the artifact and manifest.

```sh
python3 tools/testnet_backref.py verify batch.xdr.zst \
  --manifest batch.backref.json \
  --expected-sha256 '<independent artifact digest>' \
  --expected-manifest-sha256 '<independent manifest digest>'
```

The manifest digest binds its exact serialized bytes, including provenance metadata. The artifact digest binds the export's bytes. Verification without an independent pin checks internal consistency only. Even with both pins, the tool does not validate decoded XDR, ledger coverage, source authenticity, or consensus history. Keep sensitive data and credentials out of this public repository.

## Development

```sh
python3 -m unittest discover -s tests -v
```

See the [provenance specification](research/issue-33-testnet-backup-backref.md) and [tracking issue](https://github.com/JFWooten4/agenda/issues/33) for the remaining historical verification work.
