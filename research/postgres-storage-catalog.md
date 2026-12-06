# PostgreSQL storage location catalog

The PostgreSQL catalog records a reset-qualified archive key and its physical
S3 location (HTTPS endpoint, bucket, complete prefixed object key, byte
count, and opaque provider version identifier when supplied). Multiple
replicas can share one archive key. Missing version identifiers are stored
as NULL, never inferred from ETags. Location metadata is not independent
byte verification or evidence of consensus authenticity.

Install the optional database driver with
`python -m pip install -r requirements-postgres.txt`. Configure the catalog
connection through the private runtime environment variable
`TESTNET_ARCHIVE_STORAGE_CATALOG_DSN`; do not put connection strings in Git
or command-line arguments. Use a dedicated database, verified database TLS
for remote connections, and appropriate PostgreSQL privileges. Run
`python tools/catalog-storage.py init` once with the schema owner's
credentials, then use a restricted publisher role with SELECT and INSERT
on the catalog table. Readers need only SELECT.

With the existing isolated S3 deployment configuration, use
`python tools/catalog-storage.py put RESET/OBJECT /path/to/artifact` to
conditionally publish an object and persist its returned identifier.
`python tools/catalog-storage.py lookup RESET/OBJECT` retrieves all known
replica locations. The table preserves the first recorded timestamp and
rejects conflicting metadata at the same physical location. The catalog
does not grant access to stored bytes or replace the independent pin
verification workflow.

S3 publication and PostgreSQL insertion cannot share a transaction. An
upload failure creates no catalog entry, but a database failure after a
successful upload may leave an immutable object without a row. Such a
failure is reported rather than acknowledged as complete. Replay the same
command with the same trusted source bytes: a conditional-write conflict
triggers bounded SHA-256 and length verification of the existing object,
including its encryption and version metadata from the same GET response.
Only an exact match is cataloged; conflicting bytes or location metadata
fail closed. The ordinary storage put remains create-only. Never overwrite
an existing object or infer integrity from an ETag. This verifies equality
with the submitted bytes, not independent network authenticity. Back up
the database independently of the objects.

## Processing replay boundaries

Discovery refreshes reset-qualified keys (new scans intentionally record
new observations). Collection verifies retained immutable batches before
reuse. Remote publication retries as described above. Decoding and
verification are read-only; PostgreSQL ingestion commits an immutable
reset-qualified batch and its ledger rows together, rejecting conflicting
replays. Coverage is rebuilt from verified data rather than incremented,
and the queued worker advances its saved cursor only after successful
whole-object processing. A retry is not a new logical batch. Job history,
heartbeats, and observation timestamps intentionally record new attempts.
These guarantees assume the existing trusted immutable storage namespace;
they do not provide a distributed transaction or bypass abandoned locks.
The existing local collector remains unchanged; this command is the
cataloged remote publication path. No live service or credentials are
required by the test suite.
