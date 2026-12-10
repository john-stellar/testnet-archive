# Least-privilege object storage credentials

Use dedicated runtime identities for each archive copy, with a nonempty literal
prefix ending at a slash boundary. Do not use the bucket owner, infrastructure
administrator, source inventory service, or general-purpose CI identity for
archive access. The S3 adapter uses the SDK credential chain; it does not need
credential values in application configuration.

## AWS S3

For a general-purpose bucket in the commercial AWS partition, generate the two
identity policies with the actual bucket and the same prefix configured in
`S3ObjectStorage.connect`:

```sh
python3 tools/storage/storage_policy.py --bucket archive-bucket --prefix testnet --role reader > reader-policy.json
python3 tools/storage/storage_policy.py --bucket archive-bucket --prefix testnet --role publisher > publisher-policy.json
```

The generator is offline and accepts only literal bucket and namespace names;
it neither provisions credentials nor contacts AWS. Assign each policy to a
separate dedicated role, preferably using short-lived workload credentials.
Use the corresponding policy as a permissions boundary where supported, too.
Do not attach additional policies or grant these principals wider permissions
through bucket policies or session grants. Configure role trust separately to
allow only the intended workload to assume the role.

| Operation | Reader | Publisher |
| --- | --- | --- |
| List with the exact namespace prefix or a narrower prefix | Yes | Yes |
| Head and get objects in the namespace | Yes | Yes |
| Put a new object with If-None-Match: * | No | Yes |
| Unconditional put, delete, change ACL or retention, or manage buckets | No | No |

The policies grant no bucket-wide enumeration, cross-prefix access, version
deletion, retention bypass, key management, or multipart-specific permissions.
The conditional PUT permission requires the header, not just application
behavior. Use a separately administered bucket policy to enforce conditional
writes for all applicable writers if other principals have access. Retention
and versioning are separate controls. These policies assume default SSE-S3;
if using SSE-KMS, separately scope necessary KMS permissions to the chosen key
and S3 use. Do not widen S3 permissions to fix a KMS denial.

See AWS guidance on [conditional writes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes-enforce.html)
and [prefix-scoped access](https://docs.aws.amazon.com/AmazonS3/latest/userguide/walkthrough1.html).

## Other S3-compatible providers

AWS IAM syntax is not portable. Create separate bucket-scoped read and
read/write application credentials using the provider's native controls.
Where prefix restrictions are unsupported, dedicate the entire bucket to
one archive copy. Deny deletion, ACL/retention changes, and administration;
if the provider cannot separate these permissions, do not use that credential
for unattended archival writes. Require atomic conditional creation as in the
[S3 adapter contract](../s3-object-storage.md). A provider that cannot enforce
that requirement is unsuitable.

## Deployment and rotation

Prefer workload identity or a protected runtime credential store; if a
provider requires static keys, inject them only into the intended service's
SDK credential chain. Never commit keys, put them in commands or URLs, share
them between copies, or print them in logs. Keep local credential files outside
the checkout with owner-only permissions. CI uses synthetic credentials only.

Before using a production namespace, test the actual identities against a
disposable pilot prefix with the same policy shape: the reader can list and
read but cannot put; the publisher can conditionally create, read, and list;
a second conditional put cannot replace existing bytes. Verify denial of an
unconditional put, out-of-prefix access, unscoped listing, and deletion using
only disposable objects. Verify retention administration is separately held.
On a failed check, do not enable the archive writer. Rotate by issuing or
assuming a replacement identity, validating access, switching the workload,
and revoking the old credential; investigate unexpected use and revoke
compromised credentials immediately.

This repository configuration does not create live identities or prove that a
particular provider account enforces the policy. The operator must apply and
verify it on the selected destination before enabling remote writes.
