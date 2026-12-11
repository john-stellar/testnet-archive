# Long-term archive retention

Enable bucket versioning before writing to dedicated AWS S3 archive buckets.
Versioning preserves older object versions and makes ordinary deletes recoverable;
it complements conditional creation and independent artifact and manifest pins.
It is not immutable WORM retention: a principal allowed to delete specific
versions or change lifecycle policies can still remove data.

Use a separate administrative identity with only the required bucket-scoped
s3:GetBucketVersioning, s3:PutBucketVersioning, and
s3:GetLifecycleConfiguration permissions. Do not add
these permissions to ingestion, publication, or public-download roles.
Confirm the destination bucket, region, and owning AWS account independently.
The following commands use illustrative names and account IDs and the standard
SDK credential chain; do not store credentials in the repository.

```sh
python tools/storage/retention.py --bucket archive-production \
  --expected-owner 123456789012 --region us-east-1 --apply
python tools/storage/retention.py --bucket archive-production \
  --expected-owner 123456789012 --region us-east-1
```

Without --apply the command is read-only and exits nonzero unless versioning is
enabled and lifecycle configuration is safe. With --apply it first checks
lifecycle configuration, enables versioning only if necessary, and checks both
protections again after a versioning change before reporting success.
An owner mismatch, provider error,
or unconfirmed setting fails closed. The tool does not disable versioning,
change MFA Delete, alter lifecycle policies, or provision buckets. It targets
AWS S3 only, not arbitrary S3-compatible endpoints.

Before production writes, allow AWS's recommended 15-minute propagation period
after first enabling versioning. Treat every completed object and version in a
dedicated archive bucket as a potentially sole verified copy. The check rejects
all enabled current-object and noncurrent-version expiration rules, even when
filtered by prefix, tags, size, age, or version count. It conservatively rejects
expiration of delete markers and unknown enabled actions as well. Disabled
rules, storage-class transitions, and cleanup of incomplete multipart uploads
are allowed; review transition costs and restoration delays separately.
Only the provider's explicit NoSuchLifecycleConfiguration response establishes
that no policy is configured. Permission or other provider failures are errors.

Run this check for every ingestion and publication bucket before importing or
publishing historical data and after each administrative policy change. Keep
expiring scratch data in separate buckets. If a rule is rejected, an authorized
administrator must remove or disable it, then repeat the check before writes.
Do not automatically rewrite lifecycle rules or assume that another copy exists.
The check is a point-in-time administrative gate, not a lock: prevent subsequent
policy changes by runtime identities and repeat the check periodically.
Keep version deletion, lifecycle changes, and versioning suspension away from
runtime identities; verify broader policies and role assumptions as well.
Consider Object Lock for archives requiring protection against administrators,
with a separately approved retention period and mode. Do not enable irreversible
retention settings implicitly.

For other providers, use native versioning or immutable retention controls and
verify them through their own administration interfaces. For each independent
archive copy, record the verified setting and its timestamp outside the bucket.
Periodically repeat the read-only check and test recovery using disposable
objects in a dedicated test bucket. Verify both restored bytes and manifests
against independently retained pins. Existing versions and already-deleted
objects are not retroactively protected by this configuration.

The repository provides configuration and verification tooling plus offline
regression tests. Actual bucket configuration requires an operator-provided
bucket and authorized administrative identity; CI does not contact live storage.
