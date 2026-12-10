# Permanent retained download redirects

The stable route `/api/download?reset={reset}&key={encoded-key}` resolves an exact
Stellar Testnet Galexie batch key against a publisher-maintained list of
independently retained and verified **public** archive objects. This route is
separate from the source link at `downloads.html`. Never change the meaning of
a reset-qualified reference or infer a target by searching another reset.

The Python serverless handler is `api/download.py`. Deploy it alongside the
static `web/` explorer, and set `ARCHIVE_PUBLIC_DOWNLOAD_ORIGIN` server-side
to the HTTPS origin of a **separate public publication namespace**. This origin
must provide anonymous read access to the exact `/{reset}/{key}` paths and
must not be the upstream Galexie bucket, a private ingestion bucket, or a
credential-bearing URL. The route never signs URLs, uses browser credentials,
or contacts the original source. Keep private ingestion and publisher roles
separate as described in [storage permissions](../storage/permissions.md).

The deployment publisher maintains `web/public-downloads.json` with schema
`stellar-testnet-public-downloads-v1` and an `objects` list. Each entry
contains the exact `reset`, case-preserved `key`, lowercase 64-digit
`sha256`, positive integer `size_bytes`, and `verified: true`. For example:

```json
{
  "schema": "stellar-testnet-public-downloads-v1",
  "objects": [
    {
      "reset": "2025-06-18",
      "key": "FFFFFFFD--2-3.xdr.zst",
      "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "size_bytes": 1234,
      "verified": true
    }
  ]
}
```

This is a schema illustration, **not** a published archive claim. The
committed initial catalog contains no objects. A trusted publisher must
verify the retained bytes against independently pinned SHA-256 and size,
verify successful public publication to the separate destination, prevent
duplicate reset/key entries and conflicting versions, and atomically deploy
the catalog only after the corresponding immutable object exists. The
gateway checks the publication assertion; it does not reread object bytes or
establish consensus authenticity. Do not treat a source listing, S3 ETag,
unverified import, or database row as publication approval. Do not commit
actual artifacts, credentials, or signed URLs.

Responses are 307 with `Cache-Control: no-store` for an exact published
object, 400 for malformed or ambiguous identifiers, 404 for a valid but
unpublished identity, and 503 for invalid/unavailable publication metadata
or missing/unsafe destination configuration. A fresh request can resolve
to a replacement retained public origin without breaking the permanent
reference; therefore do not cache the target as a permanent HTTP 308.
Neither error case falls back to upstream data.

Run the offline Python tests with `python -m unittest discover -s tests -t . -v`
and browser URL contract tests with `node --test tests/*.test.mjs tests/*/*.test.mjs`.
Both are included in the existing Archive integrity workflow.

## Redirect and publication-origin limits

The redirect gateway applies a process-local request budget and returns 429
with Retry-After when exhausted. It cannot account for bytes transferred by
the separate publication origin or enforce a quota across serverless instances.
Before enabling anonymous publication, configure trusted ingress rate limits
and aggregate bandwidth, per-client download quotas, and connection and
transfer timeouts on the publication origin itself. Monitor origin egress and
rejections; configure budget alerts and an emergency suspension procedure.
Direct artifact delivery has additional application-level verification and
concurrency limits described in [public artifact downloads](../public/artifact-downloads.md).

For a self-hosted static publication origin, use the [reference Nginx
configuration](../../deploy/public-origin/README.md) to offload exact-byte
transfers and configure bounded shared caching without caching the redirect.
