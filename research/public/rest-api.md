# Public REST API v1

The public HTTP API is versioned under `/api/v1`. Additive resources and
fields may be introduced within v1; incompatible changes require a new
major version. Unknown versions return 404 without an implicit fallback.

| Method | Route | Purpose |
| --- | --- | --- |
| GET, HEAD | `/api/v1` | JSON discovery of version and endpoints |
| GET, HEAD | `/api/v1/health/live` | Process liveness without a storage read |
| GET, HEAD | `/api/v1/health/ready` | Mandatory source-catalog readiness |
| GET, HEAD | `/api/v1/source-inventory` | Paginated source observations |
| GET, HEAD | `/api/v1/resets` | Reset discovery records |
| GET, HEAD | `/api/v1/coverage` | Source-observed and imported ledger ranges |
| GET, HEAD | `/api/v1/provenance` | Public source provenance evidence |
| GET, HEAD | `/api/v1/verifications` | Public verification evidence |
| GET, HEAD | `/api/v1/contracts/{contract}/activity` | Reset-qualified contract activity |
| GET, HEAD | `/api/v1/operations` | Reset-qualified operations |
| GET, HEAD | `/api/v1/contract-events` | Reset-qualified contract events |
| GET, HEAD | `/api/v1/transactions` | Reset-qualified transaction listing and retrieval |
| GET, HEAD | `/api/v1/search` | Reset-qualified public search |
| GET, HEAD | `/api/v1/artifacts/download` | Published artifact bytes and ranges |
| GET, HEAD | `/api/v1/accounts/{account}/activity` | Reset-qualified account activity |
| GET, HEAD | `/api/v1/manifests` | Published archive manifest listing and original bytes |

See [reset and coverage endpoints](reset-coverage-api.md) for detail routes and catalog configuration.

The source inventory endpoint retains the existing `reset`, `status`,
`limit`, `offset`, `scan_id`, and `cursor` parameters and success responses.
Its data describes upstream listings, not imported or verified archive records.

Responses have `Content-Type: application/json; charset=utf-8` and
`Cache-Control: no-store` by default. Errors use a machine-readable v1 object:
`{"error":{"code":"invalid_request","message":"...","detail_code":"invalid_query","status":400}}`.
Existing category codes remain stable: `invalid_request` (400), `not_found`
(404), `method_not_allowed` (405), `conflict` (409), `rate_limited` (429),
and `unavailable` (503).
A generated JSON or CSV response is limited to 8 MiB (8,388,608 encoded
bytes). Oversized responses return 422 with code and detail code
`response_too_large`; reduce the page limit or narrow the filters. A single
oversized record is rejected intact, never truncated. HEAD reports the same
status and Content-Length as GET without the body. Failed exports have no
attachment or continuation headers. Original published manifest bytes and
verified artifact downloads retain their separate 256 KiB and 1 GiB ceilings.

Unexpected server errors use `internal_error` (500); other HTTP errors use
`http_error`. See [standard error responses](../source/inventory-api.md#standard-error-responses)
for specific reason codes. HEAD omits the body; write
methods return 405. This service never exposes administrative actions.

Public query strings are limited to 8,192 characters and must use well-formed percent encoding and UTF-8. Control characters, unknown or repeated parameters, invalid identifiers, and out-of-range page sizes are rejected. Database reads bind request values as SQLite or PostgreSQL parameters; any SQL identifiers or sort directions are selected from internal constants or explicit allowlists.

## Service health

Use `GET /api/v1/health/live` to check whether the public HTTP process can
respond. It returns 200 with `{"status":"live"}` without accessing storage.
Use `GET /api/v1/health/ready` to check the mandatory source catalog. It
uses the same bounded read-only inventory query as public readers, with a
one-record page; it returns 200 with `{"status":"ready"}` only when that
query succeeds. Missing, unreadable, or uninitialized catalogs return 503
with the standard generic catalog-unavailable error. Neither probe creates
a database, returns record data, or discloses internal configuration.

These probes describe the versioned catalog API, not the optional
PostgreSQL routes, external publication origins, archive completeness, or
verification freshness. Monitor those dependencies separately. Both routes
support HEAD, reject query parameters, are uncached, and share the public
rate limit and CORS policy. Use the liveness route for process restarts and
readiness for traffic admission; avoid restarting on a catalog outage.

## Historical record caching

Successful GET and HEAD responses for exact reset-qualified ledger headers,
complete transaction envelope/result pairs, and operation details with an
imported result use `Cache-Control: public, max-age=300, must-revalidate`.
Browsers and shared caches can reuse these public representations for five
minutes without contacting the origin; once stale, they must revalidate.
The bounded lifetime accommodates corrections and reimports without assuming
the URL is permanently content-addressed.

Listings, missing records, incomplete operations, errors, exports, search,
verification evidence, and publication-controlled downloads retain
`no-store`. Contract event IDs are database-local rather than stable
reset-qualified path identities and are not cached by this policy.
Administrator endpoints are unaffected.

## Rate limiting

The public service admits up to 120 requests per direct peer address in a
60-second window by default, shared across public routes and methods.
Use `--rate-limit` to configure the positive request allowance. Rejected
requests return HTTP 429, the standard JSON error envelope with
`rate_limited`, and an integer `Retry-After` header; HEAD has no body.
The limiter is process-local, thread-safe, and retains at most 10,000 active
peer windows. New peers are temporarily rejected when that capacity is full.

The service deliberately does not trust forwarded identity headers. Behind a
reverse proxy, the backend allowance is shared by requests from that proxy;
configure the proxy's own trusted per-client and aggregate request limits,
and tune the backend allowance to the deployment. Multiple API processes
have independent counters. This is not a substitute for ingress-level
connection and distributed rate limits.

## Browser cross-origin policy

All published read-only HTTP API services return a fixed
`Access-Control-Allow-Origin: *` on GET and HEAD responses to their public
route namespaces, including errors and published artifact/manifest responses.
The data is public and must not depend on cookies or authorization headers.
Browser clients should use `credentials: "omit"`; the services never advertise
`Access-Control-Allow-Credentials` or allow authorization in preflight.

A valid OPTIONS preflight with an Origin and a requested GET or HEAD method
returns 204 without accessing storage. Only the Range request header is
explicitly permitted in addition to browser-safelisted headers. ETag,
Accept-Ranges, Content-Range, and Content-Disposition are exposed for browser
download and verification clients. Other methods and non-public routes do not
gain CORS permissions; ordinary OPTIONS without a preflight remains rejected.

Do not apply wildcard CORS at a shared reverse proxy or to administrator,
import, or session endpoints. Those routes remain same-origin and retain their
authentication and CSRF controls. The permanent download redirect is a
navigation endpoint; any cross-origin byte fetch from its destination depends
on the separately deployed publication origin's policy. CORS is not an access
control or a substitute for rate limiting or authorization.

Valid preflight requests also consume the public service rate-limit allowance.

Run from the repository root with an existing SQLite source catalog:

```sh
python3 tools/source-inventory-api.py ./source-objects.sqlite3 --host 127.0.0.1 --port 8080
curl http://127.0.0.1:8080/api/v1
curl 'http://127.0.0.1:8080/api/v1/source-inventory?limit=10'
```

Missing databases are not created, and public requests never fetch upstream
listings. The static Vercel explorer does not host this service yet. Its
existing permanent HTML record URLs are unaffected.
