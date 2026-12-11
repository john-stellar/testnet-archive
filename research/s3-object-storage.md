# S3-compatible storage adapter

`tools/s3_object_storage.py` implements the provider-independent
`ObjectStorage` protocol using an S3 client from boto3. Install the repository
requirements and use a dedicated existing bucket and noncolliding object prefix.

```python
from tools.s3_object_storage import S3ObjectStorage
from tools.object.storage import LocalObjectStorage, copy_objects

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
namespace; see [storage credential policies](storage/credentials.md) for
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
then temporary disk). By default, objects through 64 MiB use one PutObject
with ContentLength and If-None-Match: *; larger objects use sequential multipart
uploads, with the same condition on CompleteMultipartUpload. The endpoint must
enforce both conditions atomically; never use an endpoint that ignores them.
A precondition failure is a FileExistsError; a conflict or unsupported
conditional request propagates, without an unconditional fallback.

The default part size is 64 MiB (configurable from 5 to 64 MiB), with at most
10,000 parts and one part buffered for upload at a time. The default total
object limit is part size multiplied by 10,000 (625 GiB with default parts).
Set max_object_bytes to a smaller hard limit if needed; max_put_bytes now
controls the single-PUT threshold (maximum 5 billion bytes), not the total
object limit. The entire source is staged before any remote request, so
oversized objects and input read failures cannot initiate an upload. Allow
sufficient trusted temporary disk space for the configured object limit.

Multipart initiation requests SSE-S3; both initiation and completion must
confirm encryption. Part ETags are opaque completion tokens, not integrity
proofs. On a failed part or completion, the adapter attempts to abort only
the in-progress upload ID and preserves the original failure if cleanup also
fails. Grant the publishing identity AbortMultipartUpload in addition to
PutObject, and configure lifecycle cleanup for incomplete uploads left by
crashes or failed aborts. If completion is ambiguous, independently verify
any existing object before treating it as retained; do not delete it.

Both single-PUT and multipart publication must also pass a fresh GET of the same key. The adapter
computes SHA-256 and byte count while staging the source and independently
recomputes both from the downloaded bytes in bounded chunks. ETags are never used to prove integrity, including when an ETag looks like a content digest. This requires
GetObject permission for writers, adds a full object read and associated
transfer costs, and verifies the bytes visible at the time of that read.
Missing, denied, truncated, oversized, or altered responses fail the upload.
A failure after publication may leave the immutable object present; do not delete,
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
retained pins. Cold-tier restores are separate work.

Offline SDK stub tests cover request parameters, conditional creation, streamed
reads, independent upload readback (including misleading ETags and same-size
corruption), truncated data, pagination, encryption, HTTPS enforcement,
multipart boundaries, bounded input, conditional completion, aborts, and
error handling. The dedicated object-storage integration workflow also exercises the real SDK
HTTP transport against a local Moto S3 emulator over certificate-verified HTTPS,
using synthetic credentials and disposable buckets. It checks reset-prefix
isolation, paginated listings, immutable single-PUT replay, version metadata,
streamed local-to-S3-to-local transfers, and multipart publication. Run it locally
with Python 3.12, OpenSSL, and the repository's base dependencies:

```sh
python -m pip install 'moto[server]==5.1.19'
python -m tests.object.storage_integration -v
```

No live bucket or production credentials are used in CI. Emulation does not
establish real provider encryption at rest, IAM policy enforcement, durability,
or atomic multipart conflict semantics; validate those against the selected
provider before production deployment.

For separate worker, publication, and public-download permissions, see
[storage permissions](storage/permissions.md). Use different execution identities
and dedicated private and published buckets; never reuse ingestion credentials
for public downloads.
