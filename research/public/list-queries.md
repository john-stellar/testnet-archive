# Public list query conventions

Public collection routes use reset-qualified keys, not ambiguous ledger numbers.
Use a canonical ISO reset date in the `reset` filter where supported; keep
resource-specific filters unchanged between pages. Unknown or repeated query
parameters, malformed cursors, and unsupported sort orders are HTTP 400.

- `limit`: integer 1–1000 (default 100 for paginated requests); may change between cursor requests. Reset and coverage requests without pagination or sorting controls return up to 1000 results; follow any continuation cursor. Other routes may enforce smaller resource-specific limits.
- `sort`: `asc` or `desc` over the complete resource key. Source inventory,
  reset, and coverage lists default to ascending for compatibility. The
  PostgreSQL archive readers retain their newest-first default.
- `cursor`: opaque continuation from `next_cursor`, or omit for the first
  page. Null means the end. Keep the route, filters, and sort unchanged.
  Cursors identify positions and are not credentials.

For source inventory the key is (reset date, object key); for reset and coverage
lists it is reset date. Source inventory preserves its older scan-ID and offset
contract, but cursor requests never use offset. A changed source scan returns
409. Reset and coverage cursors also bind to the visible collection (including
imported coverage where applicable), returning 409 if that collection changes.
Restart with no cursor. Detail routes do not accept collection parameters.

PostgreSQL archive readers use indexed reset, ledger, and transaction keys as
applicable, seeking strictly past the previous position in either direction.
They retain existing descending cursor scopes. These readers operate on live
history rather than a pinned multi-request snapshot; newly published records
may be visible depending on their position.

New collection handlers should use the shared validation and token helpers in
`tools/public/public_query.py` and bind cursors to their resource and filter scope.
