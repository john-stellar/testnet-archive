# Conflicting upstream object versions

Bulk imports and queued historical imports re-download previously imported objects
within the configured compressed-byte limit, under the same per-object lock as
initial collection. They verify the local canonical manifest and bytes first,
then compare SHA-256 values of the complete upstream response. ETags, timestamps,
and equal lengths are not proof of equality.

A differing complete response is preserved beside the original backup in a hidden
directory named `.<batch-name>.conflict-<observed-sha256>`. It contains
`artifact.bin` (the exact observed bytes) and `conflict.json` (source URI,
original and observed SHA-256, observed size, and response headers). A repeated
observation of the same digest verifies the retained evidence rather than
overwriting it. A different reset or key has independent evidence. The
conflicting response is not trusted as valid XDR; it is not a published backup,
does not contribute to coverage, and is never automatically promoted.

Imports report the conflict as a failure; canonical files remain untouched.
Incomplete responses and invalid local backups fail without recording a new
conflicting version. Inspect evidence out of band and retain it with the private
archive, subject to storage limits and operator review. Do not publish these
directories or treat their contents as canonical history. Scheduled missing-only
collection is not a continuous upstream revalidation service: use a bulk or
queued re-import to check previously imported objects.

Follow the [administrator conflict-resolution procedure](administrator/conflict-resolution.md) for evidence review, disposition, and verified recovery.
