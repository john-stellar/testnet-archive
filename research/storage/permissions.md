# Separate ingestion and public download permissions

Use separate buckets and separate identities for the private ingestion namespace
and the published archive. Do not expose an ingestion bucket, its manifests, or
its credentials through a public endpoint. A dedicated publisher transfers
only independently verified, approved artifacts and public manifests to the
publication bucket. The public application uses only the published namespace.

| Identity | Private ingestion | Published archive |
| --- | --- | --- |
| Ingestion worker | List scoped prefix, read/head, conditional create, abort incomplete uploads | None |
| Trusted publisher | Read/head known keys | Read/head, conditional create, abort incomplete uploads |
| Download gateway | None | Read/head known keys |
| Anonymous visitor (optional direct access) | None | Read/head known keys only |

No runtime role receives object deletion, ACL changes, retention administration,
bucket policy administration, or unrestricted bucket listing. Keep those
administrative responsibilities separate. Writers may abort incomplete multipart
uploads only within their writable namespace; this does not permit deletion of
completed objects. A publisher should copy an explicit
list of verified keys, not mirror the entire staging namespace. The existing
S3 adapter uses conditional creation; retain that behavior and independently
verify published bytes before making their links visible.

## Generate and apply policies

For AWS S3, generate separate IAM identity policy documents offline:

```sh
python tools/storage/permissions.py private-archive published-archive --prefix testnet
```

Replace the illustrative bucket names with dedicated existing buckets. Apply
each generated identity policy only to its corresponding dedicated role. Use
the SDK credential chain in the ingestion worker and trusted publisher, with
different execution identities, and keep the gateway's read-only credentials
server-side. Never ship ingestion credentials to a browser or reuse a worker
role for public requests. Each runtime identity policy explicitly denies object
and version deletion, retention changes, and governance-retention bypass within
both archive namespaces. Bucket deletion, lifecycle changes, versioning changes,
and Object Lock configuration changes are denied for both dedicated buckets.
The single-namespace policy generator (tools/storage/policy.py) applies the
same denials to its configured namespace and bucket.

These identity-policy denials override other allows for the same principal, but
do not protect against separate administrators, existing lifecycle expiration,
or a principal that can remove its own identity policy. Review lifecycle rules,
remove broader grants, review resource policies and role assumptions, and use
equivalent permissions boundaries where applicable. Configure versioning and
independently administered backups as separate layers. No live storage policy
is applied by this generator.

Keep both buckets private by default and use the read-only gateway for public
downloads. For an intentional direct public S3 endpoint, pass
`--anonymous-download` to additionally generate a bucket policy granting only
GetObject (including HEAD) on the published prefix. Apply it only to the
publication bucket, after reviewing public access blocks, bucket ownership
settings, and existing grants. Do not weaken the private bucket's public
access blocks. Do not grant public listing or write access. Use a separate
publication bucket even for providers that only support bucket-wide public
access. Never include private content in that bucket.

The generated documents use AWS IAM syntax and the commercial AWS ARN partition.
Other S3-compatible providers may use distinct bucket-scoped tokens or access
controls; configure equivalent independent identities and restrictions rather
than assuming AWS policies are accepted. No policies are installed by the
generator and no live bucket is provisioned by this change.

Before enabling public access, test using the actual distinct identities:
ingestion can create and read private objects but cannot access the publication
bucket; the publisher can read approved private keys and conditionally create
published objects; downloads can GET/HEAD published keys but cannot list,
write, delete, read private keys, or read unrelated prefixes. Check anonymous
requests separately, including the absence of private access. Use disposable
test objects and independently verify retention and conditional creation.
Offline unit tests cover the generated policy scope, not the provider's actual
authorization configuration.
