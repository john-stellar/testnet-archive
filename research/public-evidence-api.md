# Public provenance and verification endpoints

The existing read-only API server can expose PostgreSQL archival evidence
alongside the SQLite source inventory and reset coverage routes. Configure a
read-only PostgreSQL account with SELECT on archival_objects,
archive_object_provenance, archive_verification_results, and
archive_current_coverage. Set ARCHIVE_EVIDENCE_DSN in the service manager runtime
rather than in a command-line argument. Do not give the public role access to administrative
audit records or write privileges. Pass the connection string via runtime
configuration rather than committing it.

```sh
python3 tools/source-inventory-api.py /data/source-objects.sqlite3 \
  --resets-database /data/resets.sqlite3
```

Both routes are optional until PostgreSQL evidence storage is provisioned:
unconfigured routes return 503, not an empty result. GET returns JSON; HEAD
returns the same status and headers without a response body. Write methods are
rejected. Responses use no-store caching. These routes never download source
objects, run verification, or modify catalog rows.

| Route | Meaning |
| --- | --- |
| `GET /api/v1/provenance` | Retained capture manifests joined to their exact reset-qualified archival objects |
| `GET /api/v1/verifications` | Stored verification observations and whether the observation currently contributes to published sequence coverage |

Each response contains `schema`, an explanatory `scope`, an `observations`
array, and an optional `next_cursor`. The provenance records expose exact
manifest and artifact SHA-256, source URI, capture time, object range,
compression, network ID, and recorded verification scope. Verification
records expose the method, outcome, observation time, verifier version, and
current-coverage participation, but never private diagnostic detail.

Both routes accept `reset` (ISO date), `artifact_sha256` (64 lowercase
hexadecimal characters), and `limit` (1–500, default 100). Verification
additionally accepts `check_kind` (`byte_integrity`,
`ledger_sequences`, or `ledger_header_hashes`) and `outcome`
(`passed`, `failed`, or `unavailable`). Continue with the opaque
`next_cursor` while preserving filters; limit can change. A cursor is a
keyset position, not a credential or a snapshot across different requests.
Repeat query names, invalid filters, and cursor scope mismatches return 400.
Unknown routes return 404 and unavailable databases return 503.

A passing verification is a stored verifier observation, not an independently
authenticated historical claim. Absent observations are unknown, not failures.
A later unsuccessful sequence check can suppress previously published current
coverage. Independent checkpoint anchors and consensus authenticity are not
implied. Provenance URIs with userinfo, query strings, or fragments are withheld from
public responses. Provenance source URI values must also be sanitized at
ingestion; do not store signed URLs or credentials in public source URIs.
