# Infrastructure configuration backups

The Infrastructure configuration backups workflow runs weekly (Monday 06:15 UTC)
and can be dispatched manually on main after a deployment configuration change.
It creates a ZIP from the exact committed Git blobs in the reviewed allowlist
in [infrastructure-backup.py](../tools/development/infrastructure-backup.py).
It includes deployment templates, unit files, the worker container and dependency
configuration, ingress and Vercel configuration, and database deployment settings.
Each manifest records the source commit, original Git file modes, and SHA-256
digests. The workflow tests the tool and verifies the snapshot before uploading
the ZIP and a separate SHA-256 file. PR and push runs validate without publishing.

The allowlist is intentionally not a directory glob. Review every change to
the list and ensure listed templates contain only non-secret settings and
credential references; add new infrastructure templates to the list as part of
their review. The tool does not inspect local modifications, live provider
settings, systemd overrides, environment files, credentials, or service data.
It is not a database backup, archive backup, or secret backup.

## Retention and independent copy

GitHub Actions retains the artifacts for up to 90 days, subject to repository
retention policy. The deployment operator should export the latest successful
artifact after every infrastructure change and at least weekly to private,
versioned storage in a separate account, using the commit and run ID as the
immutable snapshot identity. Verify the outer digest after download and retain
it independently. Keep at least the last known-good production configuration
and 90 days of weekly snapshots; never rely on Actions artifacts alone. Alert
on failed or missing weekly runs and independent copies older than seven days.

Maintain a separately reviewed, non-secret inventory of deployed provider
resource identifiers, regions, DNS records, network/ingress rules, storage
policies, service versions, and custom unit overrides. Record the deployment
revision and references to the authorized secret manager, not secret values.
Review this inventory after changes and retain it with each independent copy.
Do not bulk export provider environments or copy credential-bearing files.
Back up secrets only through the separately authorized secret-management
recovery process. Live configuration export, independent storage provisioning,
and activation are operator-owned and are not performed by this workflow.

## Recover and drill

From a trusted checkout of the recorded revision, in an isolated recovery
environment, run:

```sh
sha256sum -c configuration.zip.sha256
python tools/development/infrastructure-backup.py verify configuration.zip
```

Use the trusted independently retained digest and manifest revision to establish
provenance; a checksum stored with an untrusted archive does not authenticate it.
Extract the verified ZIP into a new empty staging directory, never directly over
a running host. Review the manifest and compare to the recorded Git revision
and separately maintained provider inventory. Reapply the reviewed templates and
operator-approved overrides through the individual deployment runbooks; restore
file modes as recorded, and inject fresh credentials from the secret manager.
Validate configuration and service health in the isolated environment before any
production cutover. Do not overwrite live infrastructure automatically.

Exercise this procedure at least quarterly and after major infrastructure
changes. Record the snapshot identity, digest verification, staging validation,
recovery elapsed time, and unresolved drift. Use the separate
[archive recovery](../research/backup-recovery.md) and
[database recovery](../research/database/backups.md) procedures for service data.
