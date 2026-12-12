# Configure archive storage providers

This runbook configures repository-supported storage adapters, not a live
provider account. Keep the upstream anonymous Galexie source, private retained
archive, independent backup, and public release origin distinct. A provider
evaluation is not proof that a provider is supported or provisioned.

## Choose the destination

| Destination | Configuration | Limits |
| --- | --- | --- |
| Local filesystem | Existing trusted persistent root for LocalObjectStorage | Requires atomic no-replace hard links; keep an independently verified off-host copy. |
| AWS S3 | Dedicated bucket, region, SDK runtime identity; omit the custom endpoint | Configure retention and permissions separately. |
| Other S3-compatible providers | Dedicated bucket, explicit HTTPS endpoint, signing region, and addressing style | Qualify the actual endpoint before use; API compatibility alone is insufficient. |

The continuous import worker currently writes to its persistent local archive
directory; see the [worker runbook](../../deploy/worker/README.md). Selecting
the S3 factory does not redirect the worker or migrate existing files. The
[provider-independent contract](../object-storage-interface.md) and
[S3 adapter](../s3-object-storage.md) describe the supported integration
points. Consult the [provider evaluation](../durable-object-storage.md) for
cost and independent-copy planning, not as an approved provider list.

## Configure the server-side S3 factory

Install the repository's base requirements in the trusted runtime. For each
deployment, select exactly one environment and provision an existing private
bucket ending in that environment's suffix. Example staging configuration
(non-secret placeholders; replace with the actual approved values):

```sh
export TESTNET_ARCHIVE_STORAGE_ENVIRONMENT=staging
export TESTNET_ARCHIVE_STAGING_STORAGE_BUCKET=archive-staging
export TESTNET_ARCHIVE_STAGING_STORAGE_REGION=us-east-1
export TESTNET_ARCHIVE_STAGING_STORAGE_ENDPOINT=https://s3.example.test
export TESTNET_ARCHIVE_STAGING_STORAGE_ADDRESSING_STYLE=path
```

For AWS S3, leave the endpoint unset. Region defaults to us-east-1, and
addressing style defaults to path; auto and virtual are also accepted.
For another provider, use its documented S3 HTTPS endpoint and signing region
and verify certificate trust and addressing compatibility. Do not disable TLS
verification. Production and development use the corresponding uppercase
environment segment in each setting name and their own bucket suffix and
identity. The factory chooses the environment as the object prefix; preserve
relative reset-qualified keys unchanged. Other environment settings are ignored.
See [environment isolation](environments.md).

From the repository root, validate the non-secret settings without creating a
client or contacting a provider:

```sh
python -c 'from tools.storage_environment import storage_settings; storage_settings()'
```

The same module exposes connect_storage() for callers that need an S3 adapter.
Supply credentials only via the standard SDK credential chain at runtime.
Do not commit credentials, DSNs, signed URLs, or provider account exports;
do not pass secrets on command lines or publish them in logs. Use separate
[least-privilege identities](permissions.md) for ingestion, publication, and
downloads. Keep the public origin separate from private storage.

Storage monitoring is independently configured: the
[quota and billing runbook](quotas.md) describes the storage alerts CLI and its
own TESTNET_ARCHIVE_STORAGE_ALERTS_ settings. Set the target explicitly to the
intended bucket and prefix (or local root); selecting an environment for the
factory does not configure the monitor.

## Provider acceptance before production writes

Record the approved provider, region, bucket and namespace, role ownership,
retention class, recovery objective, and dated cost assumptions in the private
operator inventory, without secret values. Use a disposable staging bucket and
the actual scoped identities to verify:

- TLS certificate validation, scoped HEAD/GET and complete paginated listing,
  and denial of cross-environment and private-to-public access.
- Atomic If-None-Match: * on both single PUT and multipart completion, including
  a competing writer and preservation of the existing bytes. Confirm AES256
  server-side encryption is acknowledged for uploads, and independent GET
  readback matches the original SHA-256 and size. Reject providers that cannot
  meet these requirements; do not fall back to overwrite or unencrypted writes.
- Incomplete multipart cleanup, sufficient encrypted temporary staging space,
  and handling of ambiguous upload failures without deleting completed data.
- [Versioning and retention](retention.md), independently administered copies,
  no expiration of completed archive objects, and a successful restore against
  independently retained artifact and manifest pins. Cold-tier restore is a
  separate provider operation; test availability and retrieval cost.
- Capacity and billing limits, provider-native alerts, and a separate verified
  public release path that never exposes private ingestion credentials.

The repository's offline adapter and environment tests and local S3 emulator
integration provide regression coverage, not live-provider acceptance. Preserve
the dated acceptance evidence outside the repository. If a capability is
unsupported or an acceptance check fails, stop production writes to that
destination; retain the last verified copy and investigate before retrying.
