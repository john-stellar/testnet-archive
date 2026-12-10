# Public archive statistics API

The read-only archive statistics service exposes committed imported record counts, not
source listing observations or estimates. It does not access raw XDR, initialize tables,
or make network calls to Galexie.

Start it against an already initialized PostgreSQL archive using the same PostgreSQL
connection environment as the ingestion writer:

```sh
python3 tools/archive/archive-statistics-api.py --host 127.0.0.1 --port 8081
curl http://127.0.0.1:8081/api/v1/statistics
curl http://127.0.0.1:8081/api/v1/statistics/resets
```

A production reverse proxy must provide HTTPS, authentication-independent public
read access, request limits, and a database role restricted to SELECT. The
standard-library server binds only to loopback by default and does not itself
publish the API to the deployed static site.

- `GET /api/v1/statistics` returns `schema`,
  `as_of` (UTC snapshot time), `reset_count`, and `totals` with
  `ledgers`, `transactions`, `operations`, and `contract_events`.
- `GET /api/v1/statistics/resets` returns the same schema and timestamp,
  plus an array of `resets`, sorted by reset date. Each reset includes its
  date, retained batch count, compressed bytes, ledger count, close-meta bytes,
  transaction count, operation count, and committed contract-event count.

All response data comes from the maintained `ingested_archive_statistics` table.
Each request reads one repeatable-read, read-only transaction. Distinct Testnet
reset dates remain distinct. All counts must be safe JSON integers.
An empty initialized database returns HTTP 200 with zero totals and an empty
reset array. An unavailable or uninitialized database returns HTTP 503, never
fabricated zeros. Unknown routes return HTTP 404, unexpected query parameters
return HTTP 400, and write methods return HTTP 405. HEAD mirrors GET headers
without a body. Responses disable HTTP caching.

These are ingestion statistics, not proof of consensus authenticity,
completeness, physical disk consumption, or public source availability.
The existing homepage summary file remains a separate publication snapshot.
