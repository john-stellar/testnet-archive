# Historical ledger gap discovery

Use the public Galexie listings, rather than downloaded local backups, to identify missing historical ledger ranges separately for each Testnet reset.

```sh
python3 tools/testnet/testnet-gaps.py
python3 tools/testnet/testnet-gaps.py --reset YYYY-MM-DD
python3 tools/testnet/testnet-gaps.py --reset YYYY-MM-DD --last-ledger 123456
```

Replace the example reset and final sequence with actual values. The first command scans all available reset prefixes and all their listing pages; a complete scan may take considerable time. The second scans only one reset. Supply the final ledger only if independently established for that reset.

The JSON report merges adjacent and overlapping listed object-key intervals, then reports inclusive missing ranges from ledger 2 through the highest observed ledger (or the explicitly supplied final ledger). Missing prefixes, internal gaps, and bounded trailing gaps are included in `missing_ranges`; `missing_ledger_count` counts them without double counting. An unbounded tail is marked `tail_unknown`, and an empty listing with no known end has `assessed_through: null`, not proof of complete coverage.

Pagination failures abort the report rather than turning an incomplete scan into apparent gaps. Listings are not a point-in-time snapshot: the live reset can change during a scan. The report does not assert that an unlisted ledger is irrecoverable or that listed objects are readable, decoded, or canonical. Reset prefixes absent from the bucket cannot be inferred from this listing alone.

The [public Stellar data lake documentation](https://developers.stellar.org/docs/data/indexers/build-your-own/galexie/data-lake-format#the-public-stellar-data-lake) describes reset-specific prefixes. The existing local `audit` command remains separate and checks saved artifacts.
