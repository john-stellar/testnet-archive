# Public search API

The read-only HTTP service in `tools/source-inventory-api.py` exposes
PostgreSQL-backed, reset-qualified search endpoints when the optional public
search pool is configured. These endpoints search *persisted archive tables*;
they do not consult the live Stellar network, the source-object inventory,
or browser-uploaded search-index files. The existing static Vercel website
does not automatically proxy these endpoints or provision a database.

## Configuration

Provide `TESTNET_ARCHIVE_PUBLIC_SEARCH_DSN` in the *runtime environment*
of the source-inventory HTTP process, using a least-privilege PostgreSQL
reader role. Never commit a connection string, credential file, or backup.
The service creates a bounded connection pool using
`tools/database/database_pool.py`, starts each search in a read-only transaction,
and returns HTTP 503 if the search database is not configured or available.

The public server still needs its existing SQLite source-object catalog
argument for the independent inventory, reset, and coverage endpoints.
Setting the search DSN does not change their behavior.

## Routes and query

| Endpoint | Required `q` |
| --- | --- |
| `GET /api/v1/search` | Any accepted search identifier |
| `GET /api/v1/search/ledgers` | Decimal ledger sequence, 2–4294967295 |
| `GET /api/v1/search/transactions` | Full 64-character transaction hash |
| `GET /api/v1/search/accounts` | Checksum-valid uppercase G or M address |
| `GET /api/v1/search/contracts` | Checksum-valid uppercase C address |
| `GET /api/v1/search/assets` | Canonical asset key (`native`, `credit:CODE:issuer`, `pool:id`, or `contract:id`) |

Transaction hashes are matched case-insensitively and rendered lowercase.
Asset keys are case-sensitive and use lowercase 64-character hexadecimal
identifiers. M addresses match the *exact* unsigned muxed ID and underlying
account; G addresses search the underlying base-account references.
A contract C address searches its separate contract identity domain.

The optional `reset=YYYY-MM-DD` filter restricts results to a canonical
calendar-date reset, rather than a ledger close date. Without a reset filter,
results may span many Testnet resets. Both search types preserve repeated
ledger numbers, transaction hashes, and addresses across resets rather than
assuming global uniqueness.

`limit` defaults to 25, and ranges from 1 to 100. The `next_cursor` response
field is null at the end or an opaque URL-safe token for another page. Pass
it back with the *same* `q`, reset filter, and typed route. The cursor is
bound to the normalized query, identifier kind, reset, and last returned
primary-key position. It uses indexed descending keyset seeks, never OFFSET.
Search accepts only exact identifiers and limits the raw query string to 4096
characters. Each search transaction applies a two-second PostgreSQL statement
budget without relaxing a stricter existing timeout. If storage cannot finish
within the budget, the service returns HTTP 503 rather than incomplete matches.
The existing cross-reset search and cursor contract remains unchanged.

As with other archive readers, separate requests do not constitute a
fixed database snapshot when a backfill occurs between pages.

## Response

A successful request returns JSON with schema
`stellar-testnet-public-search-v1`, `scope`, `kind`, `query`, `reset`,
`matches`, and `next_cursor`. Each match contains `reset_date` and
`ledger_sequence`. Transaction and typed activity matches additionally
include the zero-based `transaction_index`. Ledger and transaction matches
include `hash` for the archived ledger hash or transaction hash, respectively;
these are not source artifact digests.

Results from the transaction-hash endpoint require both an envelope and
its corresponding result. Typed account, contract, and asset searches report
derived transaction activity references; the absence of a reference does not
establish an absence of historical on-chain activity. These results do not
verify consensus authenticity or prove that an imported reset is complete.

A malformed query, repeated parameter, wrong typed-route identifier, invalid
StrKey checksum, invalid date, or mismatched cursor yields HTTP 400. Unknown
routes return 404. Unconfigured or unavailable PostgreSQL returns 503, not an
invented empty result. Successful empty matches require an available database.
Only GET and HEAD are supported; HEAD suppresses the response body, and write
methods return 405. Responses include no-store and nosniff headers.

The Python Archive integrity test suite checks validation and HTTP behavior;
the Database migrations CI workflow exercises SQL matching and keyset
pagination against PostgreSQL.
