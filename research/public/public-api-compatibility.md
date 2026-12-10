# Public API compatibility and deprecation policy

The versioned, read-only public HTTP interface uses major versions in its
URL prefix (currently `/api/v1/`). This policy applies to published public
HTTP contracts, including [source inventory](../source/source-inventory-api.md) and
[reset and coverage endpoints](public-reset-coverage-api.md). It does not
make the administrator API, database schema, internal Python functions, or
unpublished experimental endpoints public contracts. Permanent browser
references have their own [URL specification](../permanent/permanent-url-specification.md).

## Compatibility within a major version

A client written against a documented v1 contract must continue to work
without changes throughout the supported lifetime of v1.

- Keep documented paths, methods, query parameter names, accepted values,
  defaults, limits, response field names, types, nullability, status codes,
  and documented header semantics compatible. GET and HEAD remain read-only.
- Preserve reset-qualified record identities, units, exact integer and
  hash representations, deterministic ordering and pagination tie-breakers,
  and the distinction between unknown, empty, and zero. Never reinterpret
  source observations as imported or consensus-verified records.
- Add endpoints, optional query parameters, and optional response fields
  without changing the behavior of existing requests. Clients should ignore
  unfamiliar response fields and tolerate new values only for explicitly
  extensible enumerations. Do not add required inputs or silently narrow
  accepted input ranges.
- Treat published machine-readable schema identifiers as contracts. Additive
  fields can retain the identifier when compatible; incompatible changes
  require a new schema identifier and, for HTTP contracts, a new major version.
  Preserve documented error codes and HTTP statuses; human-readable error
  messages are explanatory rather than machine identifiers.
- Continuation tokens are opaque. Keep accepting tokens issued by supported
  versions while their documented validity conditions hold. A documented
  expiration or stale-scan conflict may require restarting pagination; an
  implementation upgrade alone must not invalidate otherwise valid tokens.

The source inventory's legacy `offset`, `scan_id`, and `next_offset`
remain supported in v1 alongside `cursor` and `next_cursor`. Cursor
pagination is preferred for new clients; this recommendation is not a
scheduled removal. A changed scan still returns 409 for a stale continuation.
No sunset date is currently announced.

## Breaking changes and deprecation

A breaking change requires a new major URL prefix, with the old and new
versions available concurrently. Do not redirect old clients to an
incompatible response or remove a field from a supported version. Bug fixes
that restore documented behavior do not require a new major version, but
document observable corrections and add a regression test.

Before retiring a published endpoint or major version:

1. Publish a dated notice in the repository's API documentation and release
   notes, naming the affected paths or fields, replacement, migration
   examples, support contact (the repository issue tracker), and earliest
   retirement date. Maintain a discoverable link from the old documentation.
2. Keep the old contract available for at least 180 days after both the
   notice and the compatible replacement become generally available. Extend
   the overlap if the replacement is not ready; do not promise a retirement
   date before these conditions are met.
3. For an endpoint being retired, advertise the deprecation in HTTP
   responses with the `Deprecation` header (RFC 9745 structured date) and
   a `Link` header with relation `deprecation` pointing to the notice.
   Once a retirement date is committed, include `Sunset` (HTTP-date,
   RFC 8594). Apply the same headers to HEAD responses. Field-level notices
   belong in the documentation; do not mark an entire route deprecated
   solely because a field has a replacement.
4. Keep migration examples and the old contract's regression tests through
   the support window. At retirement, return a documented 410 response for
   the retired route where practical; retain historical documentation and
   migration links.

An urgent security, legal, or data-integrity incident may require a shorter
window. Record the exception, affected contracts, reason, mitigation, and
migration guidance publicly as soon as it is safe to do so. This exception
does not justify silently changing unrelated contracts.

## Change review and verification

Every PR changing a public HTTP contract must identify affected versions,
classify the change as compatible or breaking, update the relevant endpoint
documentation, and add or update tests. Review request and response shapes,
status codes, headers, ordering, pagination continuity, and unknown versus
empty values against the last supported contract. Keep regression fixtures
for older requests and responses; assert required fields and their semantics
without rejecting new optional response fields. Do not replace an old
contract fixture with a new one merely to make a breaking change pass.

The Archive integrity Python matrix runs the HTTP integration regressions
on each supported Python version. In particular, the v1 compatibility tests
exercise legacy offset and cursor requests against the same retained scan,
read-only methods, and required response fields. The endpoint-specific tests
also cover reset and coverage semantics. New public endpoints must add
equivalent contract coverage before they are published.
