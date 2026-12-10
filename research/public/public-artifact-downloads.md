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
See also [permanent download redirects](../permanent/permanent-download-redirects.md) for
the separate public publication origin.
