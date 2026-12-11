# Server-rendered public record pages

The read-only source inventory service also exposes HTML at `/records`.
Its index links to bounded, cursor-paginated ledger, transaction, and operation
lists. Each list has links to retained records; no JavaScript, browser-local
file, or authentication is needed. Detail URLs contain reset-qualified
identities:

- `/records/ledgers/2025-01-02/12`
- `/records/transactions/2025-01-02/12/3`
- `/records/operations/2025-01-02/12/3/4`

The last two numeric positions use the existing zero-based API positions.
The list accepts an optional reset filter and opaque cursor, with a fixed
25-record page size. The HTML uses the same read-only readers as the public
JSON APIs and presents their scope disclaimer. A 404 only means there is no
matching retained imported record; an unavailable database returns 503.
No local file, raw XDR, or administrative information is rendered.

Serve these paths on the public source inventory service origin with its
existing PostgreSQL and operation-read configuration. The static explorer
and its fragment-based permanent references remain unchanged; those fragments
cannot be transmitted to an HTTP server. The JSON discovery response links to
the HTML index in its HTTP Link header. The HTML route is separate from the
versioned JSON API and does not change its response schemas. Cache behavior,
search-engine metadata, and sitemaps are separate concerns.
