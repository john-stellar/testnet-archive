# Archival objects and capture provenance

Migration 0003 adds two logical PostgreSQL tables to the existing
migration-managed schema. Run the normal database migration command before
using them; it preserves existing physical storage location rows.

- `archival_objects` describes a retained Testnet export by its exact
  reset-qualified archive key (reset date plus original relative Galexie
  key), inclusive ledger range, compressed byte size, artifact SHA-256,
  network ID, and compression. Equal ledger numbers or byte digests in
  different resets do not collapse distinct object identities.
- `archive_object_provenance` records each exact backreference manifest
  SHA-256, upstream source URI, capture timestamp, manifest schema, and
  verification scope. Multiple independently captured manifests can
  refer to the same immutable object. A composite foreign key binds
  each observation to the recorded artifact digest, and prevents
  accidental removal of objects with evidence.

Use the existing manifest verification and Galexie key validation routines
before populating these tables. The manifest digest is of the exact
serialized file bytes, not a reserialized JSON value. Record the object
and its evidence in one database transaction; on duplicate object keys,
compare all identity fields and reject differences rather than overwrite.
Do not include credentials or signed URLs in source URIs. The schema
enforces basic shape and referential integrity; it does not download or
validate XDR, verify hashes against the original bytes, or establish
consensus authenticity.

Physical replicas remain in `archive_storage_objects` and can be looked up
by the exact `archive_key`. This is intentionally not a mandatory foreign
key: a physical publication can precede logical import, and legacy rows
lack verified capture evidence. A matching location and byte count are
not proof that the stored bytes match the recorded digest. Existing
SQLite discovery stores and ledger-ingestion workers are unchanged;
populating the new schema from those sources requires verified imports,
not a blind backfill. Keep these tables in the restricted migration-managed
schema and grant readers only the access they need.
