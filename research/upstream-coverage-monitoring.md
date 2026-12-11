# Upstream historical coverage monitoring

The scheduled Source inventory refresh workflow compares a complete public
Galexie listing with the last successful inventory artifact. It runs daily,
and can also be started manually from the Actions tab. Pull-request runs
exercise the scan and tests without reading a main-branch baseline or creating
an issue.

## What is compared

The monitor keeps reset dates and exact relative object keys separate. For
each reset, it merges the listed inclusive ledger intervals and compares the
current union with the previous successful union. The report identifies:

- newly visible reset prefixes and prefixes no longer returned by the listing;
- ledger ranges newly listed upstream or no longer listed;
- new and missing object keys, including late arrivals in older resets; and
- changes to listed size, ETag, LastModified, or StorageClass when both
  observations provide the relevant metadata.

A new key that covers an already-listed range is an object-level change, not
new ledger coverage. A changed ETag is an opaque storage observation, not a
content digest. Missing keys or ranges are not proof that history is
irrecoverable, and the monitor never deletes or overwrites retained archive
objects.

## Baseline and alerts

The workflow downloads the latest successful main-branch `source-inventory`
artifact that is still retained. It stores the complete current inventory and
the discovery comparison in the next artifact, retained for 30 days. The first
scan, or a scan without a retained prior artifact, establishes a baseline and
does not report all currently visible history as a new change.

Each run writes a GitHub Actions job summary. A change to reset visibility or
the union of ledger ranges creates an open issue titled
`Upstream historical coverage changed`; later coverage changes are added to
that issue as comments until it is closed. Object metadata or key changes that
do not change the ledger-range union remain visible in the job summary but do
not create a coverage alert. A completed listing is required before the
baseline artifact is replaced.

The operator's local systemd inventory timer uses the existing snapshot at its
destination as the next baseline. Its JSON report includes the same
`discovery.coverage_changes` data and the full observation history. Keep this
state on persistent operator-owned storage, outside the public web directory
and version control.

## Evidence limits

The monitor compares public S3 listing metadata only. It does not download
objects, verify bytes, decode ledgers, or establish consensus authenticity.
The listing is not an atomic upstream snapshot, so observations can reflect
concurrent source updates. A missing or changed listing entry is an
investigation signal, not an instruction to alter archived data. See
[automated batch discovery](automated-batch-discovery.md) for the underlying
reset-aware comparison contract.
