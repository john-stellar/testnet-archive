# Public artifact download API

The read-only endpoint `GET /api/v1/artifacts/download?reset={reset}&key={encoded-key}`
serves exact compressed Testnet batch bytes. `HEAD` returns the same status
and metadata without a response body. Single-byte ranges are supported with
`206`, `Content-Range`, and `Accept-Ranges: bytes`; invalid ranges return
`416`. The identity is the exact reset date and original reset-relative
Galexie key, including its partition and compression suffix.

Launch the existing public API service with its source catalog plus
`--publication-catalog /path/to/public-downloads.json` and
`--published-root /path/to/public-releases`. These are operator-supplied
paths, not bundled private ingestion directories. Neither option is
configured automatically. The trusted publication catalog uses the
`stellar-testnet-public-downloads-v1` schema established by the retained
download gateway: `objects` entries have `reset`, `key`, lowercase
`sha256`, positive `size_bytes`, and `verified: true`. The public
storage root contains exact `{reset}/{key}` objects. A trusted publisher
must verify source bytes against independent pins, publish immutable
anonymous-release copies, and update the catalog only after publication.

The endpoint checks the exact publication record, streams the permitted
local object into bounded temporary storage, verifies byte length and SHA-256
before sending response headers, and then streams that verified snapshot.
The hard size ceiling is 1 GiB per object. Responses include an artifact
digest ETag, attachment filename, `no-store`, and `nosniff`. No private
storage URL, signed provider token, upstream network request, or inferred
source inventory row is used. A valid but unpublished identity gives 404;
malformed references give 400; invalid publication metadata, unavailable
storage, and byte mismatches give 503. A disabled endpoint also gives 503.
This is byte integrity against an operator assertion, not proof of consensus
authenticity or an independently trustworthy digest.

The endpoint is distinct from the permanent reference route
`/api/download`, which may redirect to a separately hosted public copy.
Do not embed ephemeral storage URLs in permanent references. Tests run in
the existing Python unittest CI suite and exercise whole responses, HEAD,
ranges, reset isolation, publication conflicts, and changed bytes.

## Download abuse prevention

The direct download handler applies process-local request and verification-byte
budgets and a nonblocking concurrent-download limit. Both GET and HEAD consume
admission capacity; range requests are charged for the entire object that must
be verified, not merely the selected bytes. Rejections return 429 with
Retry-After and no-store, without staging or sending unverified content.
Budgets use monotonic time and bounded state; slots are released on errors.

The defaults allow a burst of 120 requests and 2 GiB of verification work,
refilled over 60 seconds, with at most two simultaneous direct downloads.
These are conservative initial service limits, not user-specific quotas.
Deploy behind a trusted ingress with per-client request and byte limits,
connection and transfer timeouts, and aggregate egress limits across replicas.
Do not trust client-supplied forwarding headers for client identity. Monitor
429s, resource utilization, and egress, and adjust limits to available capacity.
See also [permanent download redirects](../permanent/download-redirects.md) for
the separate public publication origin.

## Production acceptance: independent original exports

Use an anonymous HTTP client on a machine that has no explorer session,
database access, private storage credentials, or upstream collector access.
Select an explicitly published reset/key from the trusted publication
catalog, and obtain the expected compressed byte length and SHA-256 from
the independent source pin, not from HTTP headers alone.

1. Request the permanent retained download URL from the public explorer
   with the exact reset and URL-encoded original key. Require a 307 to the
   configured separate HTTPS publication origin. Do not accept an upstream
   Galexie redirect, a private URL, or a signed URL.
2. Fetch the resulting public object using a fresh anonymous GET with
   `Accept-Encoding: identity`, saving the response body as the original
   `.xdr.zst` or `.xdr.zstd` file. Require HTTP 200, the original compressed
   length, and a matching SHA-256 (for example, use `sha256sum` on the saved
   file). Do not use a client option that decompresses the HTTP response.
3. If the direct API is deployed, independently GET the same reset/key
   through it, compare the downloaded file byte for byte against the
   independently downloaded origin file, and check HEAD and a single
   byte range against the original length and bytes.
4. Confirm the saved file can be decoded locally (for example, `zstd -t`)
   without the explorer or index. Repeat with a partitioned key and, when
   published, an identical key from another reset. A valid unpublished
   reset/key must return 404 rather than substitute another export.
5. Record the tested reset/key, independent digest and length, observed
   digest and length, public origin, UTC time, and outcome. A missing
   publication, unexpected redirect, failed download, or digest mismatch
   is a failed acceptance check; do not mark it complete based on CI alone.

The automated Archive integrity regression downloads actual synthetic
Zstandard frames via the real HTTP handler with no inventory database,
checks exact compressed bytes, decompression, independent SHA-256,
attachment naming, anonymous access, reset isolation, and range
reassembly. Existing origin and redirect tests exercise the separate
delivery layers. Synthetic CI fixtures do not prove live availability or
consensus authenticity. The repository's initial public catalog is empty;
an operator must publish real independently verified exports and run the
live acceptance procedure before claiming production availability.
