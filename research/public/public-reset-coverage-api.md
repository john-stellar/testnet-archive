# Public reset and coverage endpoints

The read-only HTTP service exposes two additional versioned endpoints alongside
[the source inventory API](../source/source-inventory-api.md). These use existing durable
catalogs and never contact Galexie, download artifacts, or initiate imports.

Prepare both discovery catalogs on the collection host using complete, successful
scans (do not place databases or credentials in `web/`):

```sh
python3 tools/persist-source-objects.py /data/source-objects.sqlite3
python3 tools/reset/reset_database.py --database /data/resets.sqlite3
python3 tools/source-inventory-api.py /data/source-objects.sqlite3 \
  --resets-database /data/resets.sqlite3 \
  --imported-coverage /data/archive-coverage.json
```

The optional `--imported-coverage` file must be a trusted, atomically published
`stellar-testnet-archive-coverage-v1` snapshot from
`tools/publish/publish-coverage.py`, not a source listing. Omit it when no imported
coverage has been published. The reset database is required for these two routes
because the source-object database alone cannot represent empty reset prefixes.
The existing `/api/v1/source-inventory` route works without either option.

All routes support GET and HEAD and return JSON (HEAD sends headers only).
They reject write methods with 405, return 400 for malformed or repeated query
parameters and invalid reset dates, 404 for unknown resets or routes, and 503
for missing or unusable configured catalogs or an absent completed source scan.
Responses have `Cache-Control: no-store`.

| Endpoint | Result |
| --- | --- |
| `GET /api/v1/resets` | Chronologically ordered discovery records, including empty and no-longer-listed reset prefixes |
| `GET /api/v1/resets/YYYY-MM-DD` | One reset's retained discovery metadata |
| `GET /api/v1/coverage` | Source-observed and imported ledger ranges for each known reset |
| `GET /api/v1/coverage/YYYY-MM-DD` | One reset's range assessment |

The collection routes accept an optional `?reset=YYYY-MM-DD` filter and
optional `limit`, `sort`, and `cursor` controls. Requests without list
controls return at most 1000 ascending results, preserving the previous complete
response for smaller collections. Requests with list controls default to 100
results (maximum 1000); follow `next_cursor` until null. Keep
the route, reset filter, and sort unchanged; changed collections return 409.
See [public list query conventions](public-list-queries.md).
Detail routes reject query parameters. Every response identifies its schema,
source, completed source-object scan ID, UTC scan time, and scope. Collection
responses put results in `resets`; detail responses use a `reset` object.

The reset records contain the retained first/last observation and check times,
latest reset-catalog visibility, batch count, compressed size, and outer ledger
bounds. These are discovery observations, *not* proof of imported data.

Coverage reports coalesce inclusive object-key ranges from the *latest completed
source-object scan*, deduplicating overlaps without enumerating individual
ledgers. `source_ranges`, `source_ledger_count`, `source_missing_ranges`,
and `source_assessed_through` represent only that scan's filename observations.
Leading and internal missing ranges can be assessed through the highest observed
ledger; the real terminal ledger, trailing gap, and later download availability
remain unknown (`source_tail_unknown: true`). An empty observed prefix has
empty source ranges, zero observed ledger count, and null assessed-through bound.

When trusted imported coverage is present, `imported_state` is `known` and
`imported_ranges` reports its reset-qualified, sequence-checked saved ranges;
`unimported_source_ranges` subtracts these from observed source ranges. A
valid empty snapshot yields an empty imported list. Without a valid configured
snapshot, `imported_state` is `unknown`, and the imported and unimported
fields are null, *not* zero. Imported range evidence is distinct from source
listing evidence and does not establish consensus authenticity.

The two discovery catalogs are refreshed independently. Their timestamps can
differ, so reset-catalog batch counts and source-scan listed-object counts may
not agree. The service does not silently synchronize, infer missing historical
objects, or promote upstream observations into verified imported coverage.
The built-in standard-library HTTP server is intended for loopback integration;
expose it publicly only behind managed TLS, concurrency, and request limits.

## Download query results

All four routes also accept `format=json` or `format=csv` for downloads,
including detail routes that otherwise reject query parameters. Use
`?reset=YYYY-MM-DD&format=csv` for a filtered collection. JSON preserves
the entire response envelope; CSV provides one row per reset (or one row
for a detail route) with stable columns and repeated source-scan provenance.
Collection downloads retain list ordering and page boundaries; CSV includes
`X-Archive-Next-Cursor` when another page is available. Nested ledger ranges
are compact JSON in CSV cells; null values are empty
cells, distinct from the JSON array `[]`. See the
[source inventory export contract](../source/source-inventory-api.md#download-query-results)
for shared attachment and error behavior.
