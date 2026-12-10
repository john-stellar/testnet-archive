# Public Galexie Testnet reset inventory

Historical discovery (`checklist-0001`). Observed 2026-12-05 at 19:03 UTC via the anonymous S3 ListObjectsV2 endpoint, using the Testnet prefix and `/` delimiter described in the [Galexie storage format](https://developers.stellar.org/docs/data/indexers/build-your-own/galexie/data-lake-format#the-public-stellar-data-lake).

| Reset date | Public data-store prefix |
| --- | --- |
| 2025-06-18 | `s3://aws-public-blockchain/v1.1/stellar/ledgers/testnet/2025-06-18/` |
| 2025-08-14 | `s3://aws-public-blockchain/v1.1/stellar/ledgers/testnet/2025-08-14/` |
| 2025-12-17 | `s3://aws-public-blockchain/v1.1/stellar/ledgers/testnet/2025-12-17/` |
| 2025-12-18 | `s3://aws-public-blockchain/v1.1/stellar/ledgers/testnet/2025-12-18/` |

The [live discovery CI job](https://github.com/john-stellar/testnet-archive/actions/runs/47557312837/job/145790396086) returned four reset dates and `next_token: null`. This is an observation of all date-shaped prefixes returned by the public listing, not a claim that these are all resets in network history, that each prefix contains complete ledger data, or that its contents are authentic consensus history.

Refresh the inventory without credentials from the repository root:

```sh
python3 tools/testnet/testnet_archive.py resets --all
```

The command follows continuation tokens until the final page and returns sorted dates. Check the live result rather than treating this dated observation as permanently current.
