# Compressed archive storage estimate

Run from the repository root:

```sh
python3 tools/estimate-storage.py > storage-estimate.json
```

The estimator uses the existing public, credential-free S3 listing client to enumerate every reset prefix and every page of valid Galexie batch keys (both compression suffixes). It sums the listed object sizes in bytes without fetching or decoding ledger payloads. Each distinct object within a reset counts once, even when two different keys declare overlapping ledger ranges; identical relative keys in different resets count separately. The JSON reports object counts and compressed bytes per reset, the grand totals, and the UTC start and finish times of the scan. Divide the byte total by 1,000,000,000 for decimal GB or by 1,073,741,824 for GiB.

This is a census of listed objects, not an extrapolation from a sample. It estimates the minimum payload space to copy the currently available batches as-is. Add separate allowances for local manifests, allocation overhead, temporary staging, redundancy, and future growth. Missing or unpublished ledger history cannot be sized by this method. S3 listings are not an atomic snapshot, so an active reset may grow while the scan runs. A failed page, repeated continuation token, or duplicate object identity aborts the estimate rather than presenting a partial sum as complete. The scan may require many listing requests.

No live total was recorded during implementation because the public bucket was not reachable from the development environment. Run the command with network access and retain its dated output before provisioning storage. Do not commit collected backups.

Source: [Stellar Galexie data lake format](https://developers.stellar.org/docs/data/indexers/build-your-own/galexie/data-lake-format).
