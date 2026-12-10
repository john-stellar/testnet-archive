# Compressed archive storage estimate

Run from the repository root:

```sh
python3 tools/estimate/estimate-storage.py > storage-estimate.json
```

To size one discovered reset, or an inclusive range within that reset:

```sh
python3 tools/estimate/estimate-storage.py --reset 2025-06-18
python3 tools/estimate/estimate-storage.py --reset 2025-06-18 --first 983500 --last 984000
```

Both range bounds are required together with the reset date. The reset must appear in the complete public reset-prefix listing. The command then scans only that reset's batch pages; it counts each physical object intersecting the inclusive range at its entire listed compressed size, even if only one ledger is requested. Distinct overlapping keys each consume storage; the reported `listed_ledger_count` counts the union of the clipped ranges instead. `missing_ranges` describes holes within the requested interval, including either boundary, and an empty selection reports zero bytes with the whole interval missing. Neither a gap nor zero bytes proves the history is permanently unavailable. No ledger bytes are prorated, and no payloads are downloaded.

The estimator uses the existing public, credential-free S3 listing client to enumerate every reset prefix and every page of valid Galexie batch keys within the selected reset(s) (both compression suffixes). It sums the listed object sizes in bytes without fetching or decoding ledger payloads. Each distinct object within a reset counts once, even when two different keys declare overlapping ledger ranges; identical relative keys in different resets count separately. The JSON reports object counts and compressed bytes per reset, the grand totals, and the UTC start and finish times of the scan. Divide the byte total by 1,000,000,000 for decimal GB or by 1,073,741,824 for GiB.

This is a census of listed objects, not an extrapolation from a sample. It estimates the minimum payload space to copy the currently available batches as-is. Add separate allowances for local manifests, allocation overhead, temporary staging, redundancy, and future growth. Missing or unpublished ledger history cannot be sized by this method. S3 listings are not an atomic snapshot, so an active reset may grow while the scan runs. A failed page, repeated continuation token, or duplicate object identity aborts the estimate rather than presenting a partial sum as complete. The scan may require many listing requests.

No live total was recorded during implementation because the public bucket was not reachable from the development environment. Run the command with network access and retain its dated output before provisioning storage. Do not commit collected backups.

Source: [Stellar Galexie data lake format](https://developers.stellar.org/docs/data/indexers/build-your-own/galexie/data-lake-format).

## Decoded and database sizing

Install the pinned dependencies, then enable representative sampling:

```sh
python3 -m pip install -r requirements.txt
python3 tools/estimate/estimate-storage.py --sample --samples-per-reset 3 > sampled-storage-estimate.json
```

For each nonempty reset the estimator divides its complete ledger-ordered object inventory into up to three equally populated chronological strata and selects the median compressed-size object in each. The number of strata is configurable. It downloads each selected object into temporary storage, verifies its complete compressed frame and individual XDR ledger sequences, and measures the decoded batch bytes and the committed SQLite database's allocated pages. The sample report retains the object key, ledger bounds, digest, measured sizes, ledger and transaction counts, and the stratum population. The projected byte count for each stratum is its listed compressed bytes multiplied by the corresponding measured-to-compressed ratio, rounded upward; totals sum the strata and resets. Empty resets or selections contribute zero. The existing reset and inclusive range flags also apply: estimates count the full intersecting objects, not only the selected ledger bytes.

The database model stores each full canonical ledger XDR as a BLOB, with a reset-qualified ledger primary key and an indexed transaction hash lookup table. This is a concrete planning proxy, not a measurement of a future production schema. Independent sample databases include repeated schema/page overhead; overlapping objects count again. The result excludes extra account, asset, contract, and operation indexes, WAL, staging space, replication, backups, and future growth. The deterministic samples cover time and typical object size but do not establish statistical confidence intervals; unusual compression ratios and transaction workloads can materially change actual storage. Increase the sample count and compare reports before provisioning.

Samples are bounded individually by `--max-compressed-bytes` (default 256 MiB) and `--max-decoded-bytes` (default 1 GiB). A selected object exceeding these limits or a failed download, size mismatch, or verification failure aborts the estimate instead of silently substituting smaller objects or omitting a reset. Temporary sample files are removed automatically. No live measurements are committed; run against the public data lake with network access.

## Transaction and event estimates

The same `--sample` report includes measured `transaction_count` and `event_count` per verified batch, `estimated_transaction_count` and `estimated_event_count` per stratum and reset, and `estimated_total_transaction_count` and `estimated_total_event_count` across the selection. Counts use the same compressed-byte ratio and upward integer rounding as storage. Empty selections and observed zero counts remain zero; a zero sample is not proof that unsampled batches contain no events.

Transactions are processing records, including failed transactions. Events are recorded non-diagnostic events: legacy Soroban metadata v3 events, and v4 operation and transaction-level events (including fee events when present). Metadata versions 0–2 have no event vectors. Diagnostic events are excluded, and absent historical events are not reconstructed. See [CAP-67](https://github.com/stellar/stellar-protocol/blob/master/core/cap-0067.md). As with storage, complete intersecting batches and overlapping objects count in full; these are workload estimates, not unique imported record counts or statistical confidence bounds.

## Incremental compressed storage

For the intended retention destination, generate an audited object snapshot using its local archive copy:

```sh
python3 tools/publish/publish-import-timestamps.py /path/to/destination-archive > retained.json
python3 tools/estimate/estimate-storage.py --retained-catalog retained.json
```

The existing timestamp catalog format contains byte- and sequence-checked Galexie object identities, including reset, full key, bounds, and compressed size. Use a fresh snapshot of the specific destination, not an upstream discovery listing or an unrelated archive. When supplied, the estimator reports retained and incremental object counts and compressed bytes separately from gross totals; exact matching objects are excluded from incremental storage. Same-range alternate keys and changed sizes are counted in full. Missing or malformed configured catalogs fail instead of silently deducting bytes. An empty valid catalog deducts nothing. Without a catalog, the original gross-only report remains unchanged.

A matching source identity and size is not proof of current upstream byte equality or continued destination retention. Refresh the audit snapshot before making decisions; do not use the estimate as authorization to skip verification during import. Coverage and sampled database, decoded, transaction, and event estimates remain gross because retained compressed objects may not yet be imported into a database. No additional destination copies, manifests, or staging are priced.
