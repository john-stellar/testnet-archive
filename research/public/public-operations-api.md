# Public operation endpoints

The read-only `/api/v1/operations` HTTP resources return records retained in
PostgreSQL `archive_operations`, with optional recorded
`archive_operation_results`. They never contact an upstream archive, parse
untrusted source objects, initiate imports, or alter retained data. The
operation schema is described in [archive operations](../archive/archive-operations.md).

Enable the routes on the existing inventory server with `--operations`:

```sh
python3 tools/source-inventory-api.py /data/source-objects.sqlite3 --operations
```

Supply PostgreSQL connection configuration through the private libpq runtime
environment of the service account. Do not put credentials in command-line
options, `web/`, repository files, API queries, or logs. Use a restricted
SELECT-only database identity. Without `--operations`, requests to these
routes return 503. The static Vercel explorer does not run this service.

| Method | Path | Purpose |
| --- | --- | --- |
| GET, HEAD | `/api/v1/operations` | List committed operations, newest reset and ledger first |
| GET, HEAD | `/api/v1/operations/YYYY-MM-DD/LEDGER/TRANSACTION/OPERATION` | Read one exact historical operation occurrence |

Listing filters are `reset` (strict calendar date), `ledger` (requires reset),
`type` (nonnegative numeric XDR discriminant), and `hash` (64 hex characters).
The optional `limit` defaults to 100 and accepts 1–100. `cursor` is an opaque
continuation token bound to the original filters. A cursor mismatch, repeated
or unknown parameter, noncanonical integer, or invalid date returns 400.
Detail requests reject query parameters. A hash is a filter, not an occurrence
identity; identical hashes in multiple resets or positions remain separate.

Each listing response includes `schema`, `scope`, `operations`, and
`next_cursor` (null on the last page). Operation rows retain the reset date,
ledger sequence, zero-based transaction and operation positions, transaction
hash, operation type discriminant, optional signed result code, and
`record_id` using the explorer's established `operation.html#...`
reference. Pagination uses bounded PostgreSQL keyset queries and the full
composite identity, not OFFSET or hash-based deduplication.

Detail responses use the same record metadata and add
`operation_xdr_base64` and `result_xdr_base64` with the exact stored bytes.
`result_code` and `result_xdr_base64` are null when no result was retained;
a missing result is not fabricated success. Lists intentionally exclude XDR
blobs. A valid detail identity with no stored operation returns 404, but does
not establish that the original history lacks that operation.

All operations are read in a read-only database transaction and use bound SQL
parameters. GET and HEAD use JSON, `Cache-Control: no-store`, and
`X-Content-Type-Options: nosniff`; HEAD sends headers without a body.
Write methods return 405 with `Allow: GET, HEAD`, and unavailable database
connections return 503 without exposing connection details. These operations
are stored observations, not independent proof of consensus authenticity or
complete Testnet reset coverage.

The dedicated Public operation endpoints CI workflow runs HTTP validation,
cursor, reset-isolation, result-presence, and real PostgreSQL migration
regressions against an ephemeral PostgreSQL 16 service.
