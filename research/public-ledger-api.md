# Public ledger listing and retrieval API

The PostgreSQL-backed, read-only service exposes ledger headers already persisted
under reset-qualified identities. It does not query live Stellar RPC, source
inventory, or upstream Galexie. Run it on a backend host with the operator's
runtime libpq connection environment, after applying database migrations:

```sh
python3 -m pip install -r requirements-postgres.txt
python3 tools/public/public-ledger-api.py --host 127.0.0.1 --port 8081
```

The default loopback listener is for integration and local use; a public
deployment needs TLS termination, connection limits, and request rate limits.
The static explorer is not itself a PostgreSQL service.

| Method | Route | Behavior |
| --- | --- | --- |
| GET, HEAD | `/api/v1/ledgers` | Newest-first ledger metadata, across resets |
| GET, HEAD | `/api/v1/ledgers?reset=2025-06-18&limit=50` | Ledger metadata for one reset |
| GET, HEAD | `/api/v1/ledgers/{reset}/{sequence}` | Exact persisted ledger header, including canonical XDR |

List pages have `ledgers` and opaque `next_cursor` (null on the last page).
Use `cursor` with the same reset filter for the following page.
Limits are 1–1000, defaulting to 100; the backing index-keyset query reads
at most limit + 1 rows. There is no OFFSET, unbounded count query, or raw
XDR in a listing. Each ledger reports `reset_date`, `ledger_sequence`,
lowercase `ledger_hash`, decimal-string `close_time`, and
`ledger_version`. Exact detail adds `previous_ledger_hash` and Base64
`header_xdr`. Every successful result identifies schema
`stellar-testnet-public-ledgers-v1` and a provenance scope.

A reset is an actual YYYY-MM-DD calendar date. Detail identities require a
reset and a canonical decimal sequence (1–4294967295), matching the persisted
header schema. Permanent explorer references retain their existing minimum of 2.
Malformed query fields,
duplicate parameters, mismatched cursors, and detail queries return 400.
Unknown routes or ledger records not present in the persisted header table
return 404. A missing database configuration or inaccessible database is
503, never a fabricated empty archive. All writes return 405, with GET and
HEAD in the Allow header. Every response is JSON with `no-store`, and HEAD
returns no body.

No historical record is inferred from a missing result: an absent database
row is not evidence that a source ledger never existed, or that its absence
has been established across complete imported coverage. There is no
cross-request consistent snapshot: backfills can appear between pages, and
cursors are navigation state, not permanent archive references or proofs of
consensus authenticity. Use the permanent `ledger.html#reset=...&ledger=...`
fragment for shareable explorer links.

Tests: `python3 -m unittest discover -s tests -t . -p 'test_public_ledgers.py' -v`.
The existing PostgreSQL keyset integration suite also exercises list and detail
responses against real migrated header tables.
