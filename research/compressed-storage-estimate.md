# Compressed archive storage estimate

Run from the repository root:

```sh
python3 tools/estimate-storage.py > storage-estimate.json
```

To size one discovered reset, or an inclusive range within that reset:

```sh
python3 tools/estimate-storage.py --reset 2025-06-18
python3 tools/estimate-storage.py --reset 2025-06-18 --first 983500 --last 984000
```

Both range bounds are required together with the reset date. The reset must appear in the complete public reset-prefix listing. The command then scans only that reset's batch pages; it counts each physical object intersecting the inclusive range at its entire listed compressed size, even if only one ledger is requested. Distinct overlapping keys each consume storage; the reported `listed_ledger_count` counts the union of the clipped ranges instead. `missing_ranges` describes holes within the requested interval, including either boundary, and an empty selection reports zero bytes with the whole interval missing. Neither a gap nor zero bytes proves the history is permanently unavailable. No ledger bytes are prorated, and no payloads are downloaded.

The estimator uses the existing public, credential-free S3 listing client to enumerate every reset prefix and every page of valid Galexie batch keys within the selected reset(s) (both compression suffixes). It sums the listed object sizes in bytes without fetching or decoding ledger payloads. Each distinct object within a reset counts once, even when two different keys declare overlapping ledger ranges; identical relative keys in different resets count separately. The JSON reports object counts and compressed bytes per reset, the grand totals, and the UTC start and finish times of the scan. Divide the byte total by 1,000,000,000 for decimal GB or by 1,073,741,824 for GiB.

This is a census of listed objects, not an extrapolation from a sample. It estimates the minimum payload space to copy the currently available batches as-is. Add separate allowances for local manifests, allocation overhead, temporary staging, redundancy, and future growth. Missing or unpublished ledger history cannot be sized by this method. S3 listings are not an atomic snapshot, so an active reset may grow while the scan runs. A failed page, repeated continuation token, or duplicate object identity aborts the estimate rather than presenting a partial sum as complete. The scan may require many listing requests.

No live total was recorded during implementation because the public bucket was not reachable from the development environment. Run the command with network access and retain its dated output before provisioning storage. Do not commit collected backups.

Source: [Stellar Galexie data lake format](https://developers.stellar.org/docs/data/indexers/build-your-own/galexie/data-lake-format).
