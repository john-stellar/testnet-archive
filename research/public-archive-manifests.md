# Public archive manifest API

The existing public source-inventory HTTP service can publish exact, original
`stellar-testnet-backref-v1` JSON manifests without exposing private ingestion
directories. Enable this optional feature with `--manifest-root /path/to/public-manifests`.
The endpoint returns 503 until configured.

- `GET /api/v1/manifests` lists approved manifest references in deterministic
  reset, exact relative Galexie key, and digest order. Optional `reset` and
  `key` filters narrow results (a key requires a reset). The default limit is
  100; choose 1–1000. Follow `next_offset` with the same filters and the
  returned `catalog_sha256`; null means no more results. A changed catalog
  returns 409, so restart pagination.
- `GET /api/v1/manifests?reset=2026-08-14&key=FFFFFFFD--2-63.xdr.zst&sha256=<digest>`
  returns the exact original JSON bytes, including whitespace, with the
  manifest digest as a quoted ETag. Use the full, URL-encoded key and a
  lowercase 64-character SHA-256 from the list. HEAD returns the same status
  and headers without a body. Non-read methods are rejected.

The operator must separately publish immutable, independently pinned manifest
copies named `<sha256>.json` directly under the public root. Review every
original manifest for sensitive metadata before approving it. The root must
be operator-controlled, never the private ingestion store. Atomically publish
`catalog.json` after publishing the corresponding copies. Its format is:

```json
{
  "schema": "stellar-testnet-public-manifests-v1",
  "manifests": [
    {"reset": "2026-08-14", "key": "FFFFFFFD--2-63.xdr.zst", "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}
  ]
}
```

The example digest is a placeholder, not an actual archive pin. Multiple
distinct capture manifests for one key are supported. The catalog is bounded
to 8 MiB, and each manifest to 256 KiB. Catalog entries are publication claims;
detail requests verify the exact SHA-256, network, reset, canonical source
identity, ledger range, artifact metadata, capture timestamp, and verification
scope before sending bytes. No upstream fetch or database write occurs.
Malformed queries return 400, unpublished identities 404, and unavailable or
corrupted publication data 503. Neither the catalog nor a matching manifest
digest verifies the artifact itself or establishes consensus authenticity.
Retain independent pins separately. The existing Archive integrity unittest
matrix exercises the HTTP contract and integrity failures.
