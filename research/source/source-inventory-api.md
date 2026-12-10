# Read-only source inventory API

Run the discovery catalog refresh first (see [persistent source objects](source-object-catalog.md)).
Then serve the existing SQLite catalog without any upstream requests or writes:

```sh
python3 tools/source-inventory-api.py /path/to/persistent/source-objects.sqlite3
curl 'http://127.0.0.1:8080/api/v1/source-inventory?limit=100'
```

The service binds to loopback by default. A production deployment should use
a managed HTTP server or reverse proxy with TLS, request and concurrency limits,
and an appropriately restricted read-only service account; the standard-library
server is for local use and integration. No hosted service is provisioned here.
For separate public and administrative deployment identities and routing, see
[service isolation](../public/public-service-isolation.md).

GET (and HEAD) on /api/v1/source-inventory exposes the public source-object
catalog as JSON. Each response includes the source, latest successful scan ID
and UTC observation timestamp, scope, objects, next_cursor, and legacy next_offset.
Each object includes its reset-qualified keys, inclusive ledger bounds, last
listed compressed size, compression, first and last observation timestamps,
and whether it was listed in the latest complete scan.

Optional query parameters:

- reset: an ISO reset date; omitted means all reset dates.
- status: all (default), listed, or missing. Missing records are retained.
- limit: 1–1000, default 100.
- sort: asc (default) or desc by reset date and exact object key.
- cursor: opaque URL-safe continuation token from next_cursor (null at the end).
  Keep reset, status, and sort unchanged; the page limit may change. The cursor includes
  the scan ID, filter scope, and the last returned reset-qualified object key.
  It is a position, not an authorization credential.
- offset: legacy nonnegative page offset, default zero; cannot be combined
  with cursor. Prefer cursor for large catalogs.
- scan_id: the returned successful scan ID, required when offset is nonzero.
  It is optional with cursor, but must match if provided. Legacy clients may
  continue using the same filters, scan_id, and next_offset. next_offset is
  null on cursor requests; follow next_cursor instead.

Ordering is by reset date and exact object key. Cursor pages seek strictly
after the previous key using the existing composite primary-key index, fetch
at most limit + 1 matching rows, and never issue SQL OFFSET. If another refresh commits
between requests, an outdated scan_id returns HTTP 409; restart pagination.
A successful empty scan is HTTP 200 with an empty array. Missing or unusable
catalogs and catalogs with no completed scan return HTTP 503, invalid queries
return 400, unknown routes return 404, and write methods return 405. Responses
are not cached. The database is opened in read-only mode per request, with
metadata and rows read in one transaction.

This endpoint exposes observed batch objects, not empty reset prefixes,
historical payload bytes, imported ledgers, or verified consensus. A missing
object's metadata is its last known observation, not proof of deletion or
present download availability. No file paths, credentials, or raw database
contents are returned. The existing Python CI matrix runs HTTP integration
tests for pagination, filtering, disappearance, read-only behavior, and errors.

## Download query results

Add `format=json` or `format=csv` to any valid GET or HEAD query to receive
an attachment. Omitting the format retains the normal JSON API response.
For example:

```sh
curl -OJ 'http://127.0.0.1:8080/api/v1/source-inventory?status=listed&limit=100&format=csv'
```

The download is the requested page, not an unbounded inventory dump. JSON
retains the full response envelope. CSV has a stable header and one row per
object, repeating source and scan provenance on each row; an empty page
contains just the header. CSV responses include `X-Archive-Scan-Id` and,
when available, `X-Archive-Next-Cursor` and `X-Archive-Next-Offset` headers.
Follow the cursor with the same filters and format to download additional
pages. CSV uses UTF-8, CRLF record separators, standard CSV escaping, JSON
booleans and nested values, and empty cells for null. Formula-like text is
prefixed with an apostrophe for spreadsheet safety. Errors remain ordinary
JSON responses without an attachment, and HEAD returns download headers only.

## Standard error responses

Public JSON routes retain the v1 nested `error` object: `code` is the
existing category, `message` is a safe explanatory message, and the additive
`detail_code` and `status` fields identify the specific reason and HTTP
status. Successful response formats are unchanged. For example:

```json
{"error":{"code":"conflict","message":"Inventory changed; restart pagination","detail_code":"inventory_changed","status":409}}
```

| HTTP status | Category | Example detail codes |
| --- | --- | --- |
| 400 | `invalid_request` | `invalid_query`, `unexpected_query` |
| 404 | `not_found` | `not_found`, `unknown_reset` |
| 405 | `method_not_allowed` | `method_not_allowed` |
| 409 | `conflict` | `inventory_changed` |
| 500 | `internal_error` | `internal_error` |
| 503 | `unavailable` | `catalog_unavailable`, `no_completed_inventory`, `reset_catalog_unconfigured` |

Other HTTP protocol errors use `http_error` with the applicable status and
standard phrase. Responses never expose exception text or request input.
HEAD returns the same status and headers as GET without a body; 405 responses
include `Allow: GET, HEAD`. Errors are not cached.
