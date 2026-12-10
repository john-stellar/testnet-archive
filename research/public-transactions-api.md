# Public transaction listing and retrieval API

The existing read-only public HTTP service can optionally query a PostgreSQL
archive whose schema has been migrated through
`migrations/postgresql/0010-transaction-envelopes-and-results.sql`.
Configure it separately from the SQLite source inventory and reset catalogs:

```sh
python3 -m pip install -r requirements.txt -r requirements-postgres.txt
python3 tools/source-inventory-api.py /data/source-objects.sqlite3 \
  --archive-dsn 'postgresql://HOST/ARCHIVE' \
  --host 127.0.0.1 --port 8080
```

The connection string above is illustrative, not an embedded credential. Keep
database credentials outside public files, shell history, and published output.
Only publish behind managed TLS, concurrency limits, and application access
controls; the built-in server is intended for local integration.

## Endpoints

| Request | Result |
| --- | --- |
| `GET /api/v1/transactions` | Newest-first, reset-qualified completed transactions |
| `GET /api/v1/transactions?reset=2025-06-18&limit=50` | Transactions restricted to one reset |
| `GET /api/v1/transactions?cursor=TOKEN` | Continue a prior list from its last item |
| `GET /api/v1/transactions/2025-06-18/2/0` | Retrieve an exact transaction occurrence by zero-based application index |
| `GET /api/v1/transactions/2025-06-18/2/HASH` | Retrieve by the 64-hex-character transaction result-pair hash |
| `GET /api/v1/transactions/2025-06-18/2/0?hash=HASH` | Verify the position and hash identify the same occurrence |

All routes support HEAD without a body, and reject writes with 405.
Invalid dates, ledger sequences, positions, filters, duplicate query keys,
mismatched cursors, and invalid hashes return 400. Unknown occurrences return
404; a missing or inaccessible configured archive returns 503. Responses use
JSON, `Cache-Control: no-store`, and the existing API error conventions.

Listing accepts `reset`, `limit` (1–1000, default 100), and an opaque
`cursor` bound to the original reset filter. The cursor contains only the
last reset, ledger sequence, and application index, encoded as canonical
URL-safe Base64 JSON. It is navigation state, not a permanent record ID,
snapshot pin, or authentication token. Listing uses the existing bounded
PostgreSQL keyset reader, selecting only completed envelope/result pairs; it
does not load raw XDR or count the entire history. Results are ordered by
reset date, ledger sequence, and application position descending. Independent
requests may observe concurrent backfills, so the cursor does not establish
an immutable database snapshot.

The collection response includes `schema`, `scope`, optional `reset`,
`transactions`, and `next_cursor` (null after the last page). Each
transaction includes `reset_date`, `ledger_sequence`,
`transaction_index`, `transaction_hash` in lowercase hexadecimal, and a
permanent `transaction.html#reset=...&ledger=...&hash=...` lookup reference.
Detail responses contain the same metadata plus original `envelope_xdr` and
`result_xdr` as Base64. The returned hash is the outer result-pair hash
for fee-bump transactions. Failed applied transactions are included.
Unpaired/staged envelopes are not published by these endpoints.

Every request uses its own read-only database transaction. Identifiers are
bound SQL parameters, and the detail join requires an envelope and its result
with the same reset, ledger sequence, and application index. No route silently
switches reset scope. A 404 means that the retained indexed records did not
contain that occurrence; it does *not* establish that the transaction never
occurred in unimported Testnet history, nor does any response establish
consensus authenticity.

The existing `Archive integrity` CI matrix runs
`tests/public/test_public_transactions.py` on Python 3.10, 3.12, and 3.14.
The PostgreSQL integration suite separately exercises the underlying keyset
reader and its indexes when `ARCHIVE_TEST_MIGRATION_DSN` is available.
