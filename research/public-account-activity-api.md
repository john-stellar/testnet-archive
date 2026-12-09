# Public account activity API

These versioned, read-only endpoints expose indexed references to canonical
Stellar G and M accounts from imported, reset-qualified PostgreSQL history. They do
not establish account ownership, authorization, successful transfers, balances,
complete network history, or consensus authenticity.

| Endpoint | Result |
| --- | --- |
| GET /api/v1/accounts/{G-or-M-address}/activity | Transaction references (default) |
| GET /api/v1/accounts/{G-or-M-address}/activity/transactions | Transaction references |
| GET /api/v1/accounts/{G-or-M-address}/activity/ledgers | Ledger references |

Optional parameters are reset=YYYY-MM-DD to select a particular Testnet reset,
limit=1..1000 (default 100), and cursor=... to continue keyset pagination.
Cursors bind the account, activity kind, and reset filter. They are positions,
not authentication tokens or durable database snapshots. Responses use schema
stellar-testnet-account-activity-v1 and include account, kind, reset, scope,
activity, and next_cursor. Each activity item has reset_date and ledger_sequence.
Transactions additionally have a zero-based transaction_index. All listings
are ordered newest first using the indexed reset-qualified tuples.

Only canonical, checksummed Ed25519 G and muxed M addresses are accepted.
G queries return indexed references to the underlying Ed25519 base account,
including references made through muxed addresses. M queries match the exact
base key and unsigned 64-bit muxed ID; activity for a different M address
is never inferred from its shared base key. An empty result means there are no
indexed references matching the query, not that an account was absent
throughout a reset. Independent coverage evidence is required for completeness.

## Service integration

The existing tools/source-inventory-api.py HTTP server exposes these routes
alongside its source-inventory, reset, and coverage endpoints. Set the
TESTNET_ARCHIVE_PUBLIC_DSN environment variable on the host to the PostgreSQL
DSN for the imported archive. Install the optional Python dependencies from
requirements-pool.txt on the service host. Use a database role with only
SELECT access to
the account history tables. The bounded connection pool opens at startup
and closes at shutdown. Without a configured pool, valid account activity
requests return 503 rather than reporting invented empty history. Database
errors also return 503. Invalid queries and addresses return 400, unknown
routes return 404, and write methods return 405. GET and HEAD are read-only.
Every JSON response sends Cache-Control: no-store.

The imported account tables are defined by PostgreSQL migrations
0004-account-activity.sql and 0017-muxed-account-activity.sql. This API does
not backfill these tables or establish their completeness. The ingestion
pipeline must populate typed account references from validated XDR before
the API can provide meaningful historical account activity. Do not put
credentials or imported databases under the static web/ directory.

Archive-integrity CI runs HTTP and cursor tests, and database-migrations CI
also exercises these routes against a migrated PostgreSQL service. Deploy
behind managed TLS, connection limits, and request controls.
