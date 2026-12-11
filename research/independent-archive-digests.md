# Independently pinned archive digests

Use a separate, trusted digest catalog to verify saved Galexie backups after
migration, restoration, or suspected corruption. The regular archive audit
checks internal consistency; this catalog binds the exact compressed bytes and
the exact serialized backreference manifest to a reset date and object key.

1. Obtain the expected artifact and manifest SHA-256 values from a trusted
   capture or separately authenticated record (the collector prints both).
   Record them in the following JSON structure. Replace the illustrative date,
   key, and placeholder hashes with actual values. Include every backup
   intended to be verified; the verifier rejects an empty catalog.
2. Preserve the catalog in an independent, access-controlled or immutable
   location. Publish or retain its exact SHA-256 through a separate trusted
   channel. Do not use a digest freshly computed from a suspect copy as the
   expected value. Do not commit collected backups or credentials.
3. Restore the backups to their original reset-specific directory layout and
   verify against the independent catalog:

```sh
python3 tools/archive/pins.py ./backups --pins /trusted/pins.json \
  --expected-pins-sha256 '<independently retained catalog SHA-256>'
```

Example catalog (not actual pins):

```json
{
  "schema": "stellar-testnet-archive-pins-v1",
  "entries": [
    {
      "reset_date": "2026-08-14",
      "key": "FFFFFFFF--0-15/FFFFFFFD--2-3.xdr.zst",
      "artifact_sha256": "<64 hexadecimal characters>",
      "manifest_sha256": "<64 hexadecimal characters>"
    }
  ]
}
```

Catalog identity is the pair of reset date and exact relative object key,
not ledger number alone. The verifier fails on missing pinned files,
unexpected manifests, duplicate identities, malformed pins, mismatched
manifest metadata, symlinked pinned paths, and digest mismatches. It returns
JSON with per-object results and a nonzero exit status on any failure.
It ignores interrupted collection staging directories. It checks files in
the catalog and flags other visible backreference manifests; it does not
inventory arbitrary files or establish complete network history.

Retain earlier catalog versions and their trusted digests when adding pins.
After an incremental import, verify the expanded catalog and require it to
preserve every prior reset-qualified key and both digests:

```sh
python3 tools/archive/pins.py ./backups --pins /trusted/current.json \
  --expected-pins-sha256 '<independent current catalog SHA-256>' \
  --previous-pins /trusted/previous.json \
  --expected-previous-pins-sha256 '<independent previous catalog SHA-256>'
```

Both catalog hashes must come from independent trusted records. The check
rejects missing or changed prior pins, permits new entries, and then verifies
all current pinned bytes using the existing strict inventory check. Run with
collection writers quiesced; a passing report is not a continuous guarantee.

A newly recorded digest establishes integrity relative to that capture, not
the historical authenticity of the original bytes. As explained in
[Galexie data integrity](https://developers.stellar.org/docs/data/indexers/build-your-own/galexie/data-lake-format#data-integrity),
independent consensus evidence is necessary for a stronger authenticity claim.
This tool makes no such claim and does not decode XDR.

The local ledger and transaction detail views (including related records in search)
can independently hash a selected original compressed artifact against a separately
retained SHA-256 for the displayed reset and source. The result distinguishes a
pin mismatch from a recorded index digest mismatch, and starts unchecked for each
observation. Files stay in the browser; artifacts exceeding 128 MiB require the
CLI. This checks only the supplied bytes, not the provenance of the supplied pin,
manifest metadata, index contents, or consensus authenticity.
