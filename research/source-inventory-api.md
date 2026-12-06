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

GET (and HEAD) on /api/v1/source-inventory exposes the public source-object
catalog as JSON. Each response includes the source, latest successful scan ID
and UTC observation timestamp, scope, objects, and next_offset (null at the end).
Each object includes its reset-qualified keys, inclusive ledger bounds, last
listed compressed size, compression, first and last observation timestamps,
and whether it was listed in the latest complete scan.

Optional query parameters:

- reset: an ISO reset date; omitted means all reset dates.
- status: all (default), listed, or missing. Missing records are retained.
- limit: 1–1000, default 100.
- offset: nonnegative page offset, default zero.
- scan_id: the returned successful scan ID, required when offset is nonzero.
  Supply the same filters, scan_id, and next_offset for the next page.

Ordering is by reset date and exact object key. If another refresh commits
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
