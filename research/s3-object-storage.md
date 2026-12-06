# S3-compatible storage adapter

`tools/s3_object_storage.py` implements the provider-independent
`ObjectStorage` protocol using an S3 client from boto3. Install the repository
requirements and use a dedicated existing bucket and noncolliding object prefix.

```python
from tools.s3_object_storage import S3ObjectStorage
from tools.object_storage import LocalObjectStorage, copy_objects

remote = S3ObjectStorage.connect(
    "archive-bucket", endpoint_url="https://s3.example.com",
    region_name="us-east-1", prefix="testnet",
)
local = LocalObjectStorage("/path/to/verified/archive")
copy_objects(local, remote, ["2026-08-14/example.xdr.zst"])
```

Omit the endpoint for AWS S3; set the region and HTTPS endpoint for the chosen
compatible provider. Path-style addressing is the default; virtual or auto
addressing may be selected. Credentials are supplied by the standard SDK chain
at runtime, not stored in this adapter or passed through the portable protocol.
Use least-privilege credentials for list, head/get, and put in the dedicated
namespace; see [storage credential policies](storage-credentials.md) for
separate reader and publisher identities. The adapter does not create buckets, delete objects, set ACLs, or
configure bucket-wide object lock or retention policies.

## Encryption

The connection factory requires HTTPS and TLS certificate verification, ignores
implicit SDK endpoint overrides, and accepts a provider endpoint only as an
explicit HTTPS URL without embedded credentials. Injected SDK clients must also
enable certificate verification. The adapter rejects non-HTTPS outgoing requests.

Every conditional upload requests AES256 server-side encryption (SSE-S3) and
requires the provider to confirm that encryption in the response. Providers
that do not support or acknowledge this mode are not supported by this adapter.
There is no fallback to an unencrypted upload. If the provider does not confirm
encryption, the upload reports failure even if an object was created; investigate
independently before retrying or accepting it.

Configure the destination bucket to require TLS and encryption for all writers
using its provider-specific policy, and verify that historical objects are
encrypted before relying on them. Existing objects are not retroactively
encrypted by this adapter. The temporary spool may contain plaintext;
provision an encrypted local volume for the system temporary directory.
No live bucket, key, or deployment policy is configured by this repository.

Uploads are staged from the current stream position (8 MiB memory threshold,
then temporary disk), and use one PutObject with ContentLength and
If-None-Match: *. The endpoint must enforce this condition atomically; never
use an endpoint that ignores it. A precondition failure is a FileExistsError;
a conflict or unsupported conditional request propagates, without an
unconditional fallback. The conservative single-PUT ceiling is 5 billion bytes;
larger objects require conditional multipart support, which is not implemented.
Every successful PUT must also pass a fresh GET of the same key. The adapter
computes SHA-256 and byte count while staging the source and independently
recomputes both from the downloaded bytes in bounded chunks. It ignores ETags
entirely, including when an ETag looks like a content digest. This requires
GetObject permission for writers, adds a full object read and associated
transfer costs, and verifies the bytes visible at the time of that read.
Missing, denied, truncated, oversized, or altered responses fail the upload.
A failure after PUT may leave the immutable object present; do not delete,
overwrite, or blindly retry it. Investigate and verify any existing object
against trusted original digests before accepting it as retained. Keep
sufficient temporary disk space and use trusted local temporary storage.

Reads return closeable SDK-backed binary streams; listings consume all
ListObjectsV2 pages, stripping the configured prefix. Missing keys map to
FileNotFoundError, but authorization, bucket, and other provider errors
propagate. A bucket must exist and permit the required operations; a generic
HEAD 404 may be ambiguous for a misconfigured bucket. Empty listings do not
prove durable retention, and neither a size nor an ETag proves archive
integrity. Continue independently verifying artifacts and manifests against
retained pins. Cold-tier restores and multipart uploads are separate work.

Offline SDK stub tests cover request parameters, conditional creation, streamed
reads, independent upload readback (including misleading ETags and same-size
corruption), truncated data, pagination, encryption, HTTPS enforcement, and error handling. No live bucket or
credentials are used in CI; validate conditional-write support against your
selected provider before production deployment.

For separate worker, publication, and public-download permissions, see
[storage permissions](storage-permissions.md). Use different execution identities
and dedicated private and published buckets; never reuse ingestion credentials
for public downloads.
