# Database storage and processing cost scenarios

Generate a completed sampled estimate for the intended reset and inclusive
ledger range using the existing verified sampler:

```sh
python3 tools/estimate/estimate-storage.py --sample --reset 2025-06-18 \
  --first 983500 --last 984000 > /tmp/sampled-storage-estimate.json
python3 tools/estimate/estimate-database-costs.py /tmp/sampled-storage-estimate.json \
  --storage-usd-per-unit-month 0.25 --processing-usd-per-hour 0.60 \
  --decoded-units-per-hour 2 --copies 2 --storage-multiplier 1.25
```

The rates above are hypothetical scenario inputs, not provider quotes or
recommended capacity. Supply dated provider rates for the chosen region and
deployment, and benchmark effective decoded bytes processed per wall-clock
hour for the intended importer, worker count, and indexing workload.
Use the aggregate hourly price of those workers and database compute during
the import, not a per-worker price paired with aggregate throughput.

The calculator consumes the complete sampled report from
`estimate-storage.py --sample`, not the listing-only report. It validates
the per-stratum byte projections and totals across resets. An unsampled,
invalid, or inconsistent report fails without printing a cost; a valid empty
selection produces zero estimates. It does not download, import, or modify
archive data, contact providers, or require credentials.

- The default billing unit is decimal GB (1,000,000,000 bytes); use
  `--unit GiB` for binary units (1,073,741,824 bytes). Both the throughput
  and storage rate use the selected unit.
- Billable database bytes = projected SQLite bytes × copy count × storage
  multiplier, rounded upward to a whole byte. Copies default to one, and
  the multiplier defaults to one; increase them for redundant storage,
  extra indexes, and capacity headroom as applicable.
- Monthly storage = billable database units × USD/unit/month. Annual storage
  = 12 × unrounded monthly storage at constant capacity.
- One-time processing hours = projected decoded units / effective decoded
  units per hour. Processing cost = unrounded hours × aggregate USD/hour.
  Include download, validation, decoding, database writes, and indexing in
  the effective throughput benchmark if they are part of the billed import.
- Each USD amount is reported as an exact decimal string rounded upward to
  cents, independently. Hours are rounded upward to thousandths. Rates may
  be zero, but throughput must be positive.

These estimates price complete intersecting source batches, including
physical overlaps, rather than only selected ledger records. The SQLite
model is a sample proxy for a future database schema; it includes raw
ledger XDR and a transaction-hash index, not all application indexes.
Sampling is not a confidence interval, and unlisted history is not priced.
Object-storage charges belong to the separate object-storage estimate.
Separately account for I/O and request charges, network transfer, reserved
capacity and minimum billing increments, idle database compute, staging,
WAL, backups, growth, and taxes. Do not double-count storage copies already
included in the provider's quoted rate. This is a planning scenario, not an
invoice, budget enforcement mechanism, or live database sizing measurement.

See [compressed storage estimates](../compressed-storage-estimate.md) for the
sample contract and verification limitations.
