# Cursor pagination for archive histories

`tools/archive/archive_pagination.py` provides bounded PostgreSQL reads for ledger
metadata, completed transactions (envelope and result), and typed account,
asset, and contract activity. These are database readers, not new hosted HTTP
routes. The existing indexes on reset-qualified positions and identity-first
activity histories support reverse chronological keyset seeks.

```python
from archive_pagination import activity_page, ledger_page, transaction_page

page = transaction_page(connection, limit=100)
while page.next_cursor is not None:
    page = transaction_page(connection, limit=100, cursor=page.next_cursor)
    # Consume page.rows.
```

Use a Python date to restrict a reset. Activity accepts canonical 32-byte
account/contract IDs or a canonical asset key, and defaults to transaction
references; set transactions=False for ledger references. Every page has
rows (tuples ordered by reset date, ledger sequence, and application position
where applicable) and next_cursor (None at the end). Cursor objects bind to
the original query kind, identity, and reset; do not deserialize untrusted
Python objects. Limits are 1–1000, and only limit + 1 matching rows are fetched.
A strict tuple comparison seeks after the last returned row, not the lookahead
row, using the full primary key as the tie-breaker. There is no OFFSET or count
query. Raw XDR is deliberately excluded from metadata pages.

Each call uses the caller's database connection and transaction isolation.
Separate read-committed requests may see new backfilled rows below the cursor
and may miss rows inserted above it. For a fixed snapshot, use one bounded
read-only repeatable-read transaction; do not hold transactions across HTTP
requests. The cursor is not a snapshot ID or authentication token.

The public SQLite source-inventory endpoint separately supports
[scan-pinned continuation tokens](source/source-inventory-api.md) and retains its
legacy offset interface. The PostgreSQL migration CI and archive-integrity
Python matrix exercise both implementations.

See [public ledger listing and retrieval](public/public-ledger-api.md) for the
read-only PostgreSQL-backed API, reset-scoped detail lookup, and bounded HTTP
pagination.

## Offline historical ledger explorer

On `web/ledgers.html`, select local search index JSON files and choose
**Browse historical ledgers** without entering a ledger sequence. The page
merges the validated indexes in descending reset-date and ledger-sequence
order, displaying at most 50 observations at a time. Overlapping sources
remain separate observations, ordered by the selected file ordinal for
ties, and every ledger link retains its reset date. Previous and Next
reuse in-memory keyset cursors and do not reload files; selecting new
files or editing the exact-sequence query clears the listing. No network
requests, offset scans across all ledger rows, or claims of complete
archive coverage are involved. The browser does not verify original XDR.
The offline browser remains separate from the PostgreSQL HTTP service.

## Individual ledger details

Open a ledger from a search or historical listing, then choose
**Open ledger detail page**. The shareable reference takes the form
`ledger.html#reset=2025-06-18&ledger=2`; a sequence is never sufficient
without its reset date. Select local search indexes again on the detail
page to view each distinct source observation, recorded artifact digest,
transaction count, and transaction hashes. Adjacent links remain within
the same reset and selected indexes; gaps are not invented. The detail
page retains files in memory across adjacent fragment navigation, but
not across a full reload. It makes no network requests or claims of
cryptographic verification. Missing observations are not evidence of
missing archive history.
