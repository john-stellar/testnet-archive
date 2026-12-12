# Permanent archive URL specification

Status: v1 compatibility contract for published references. The archive is
Stellar Testnet only. A reference identifies a historical record or lookup
scope; it is not proof that data exists, is hosted, or is authentic.

## Published URL forms

Resolve the following relative URLs against the HTTPS explorer root
(`https://testnet.wooten.link/`). The previously published
`https://testnet-archive-web.vercel.app/` origin remains supported. The same
relative paths work on a local static server. Keep both origins serving the
same routes and preserve exact reset-qualified paths, queries, and fragments.
Use the permanent HTTPS origin for newly published absolute references; do
not change origin-independent record IDs or local browser workflows.

| Resource | Canonical relative URL |
| --- | --- |
| Ledger | `ledger.html#reset={reset}&ledger={ledger}` |
| Transaction lookup | `transaction.html#reset={reset}&ledger={ledger}&hash={hash}` |
| Account history | `account.html#reset={reset}&account={account}` |
| Contract history | `contract.html#reset={reset}&contract={contract}` |
| Contract event | `contract-event.html#reset={reset}&ledger={ledger}&hash={hash}&position={position}&event={event}` |
| Native XLM | `asset.html#reset={reset}&type=native` |
| Issued asset | `asset.html#reset={reset}&type=credit&code={code}&issuer={issuer}` |
| Liquidity-pool shares | `asset.html#reset={reset}&type=pool&id={pool-id}` |
| Contract-associated asset | `asset.html#reset={reset}&type=contract&id={contract}` |
| Source batch | `downloads.html?reset={reset}&key={encoded-key}` |
| Retained batch download | `api/download?reset={reset}&key={encoded-key}` |
| Content-addressed artifact | `artifact.html#reset={reset}&sha256={sha256}` |
| Source provenance | `provenance.html#reset={reset}&key={encoded-key}&digest={sha256}` |
| Verification evidence | `verification.html#reset={reset}&ledger={ledger}&type={type}[&digest={sha256}]` |

The detail routes use fragments, not query parameters: fragments remain
client-side, and are not sent in HTTP requests. Downloads use the query
string, with the key encoded once using URLSearchParams. Emit fields in
the order above. No credentials, session IDs, temporary signed URLs,
pagination cursors, local paths, or source mirror names belong in a permanent
record identifier.

## Identifier rules

- `reset`: the actual archive reset prefix, a valid calendar date in
  YYYY-MM-DD format. It is not the ledger close or collection date. Never
  default a historical link to the latest reset.
- `ledger`: a decimal integer from 2 through 4294967295, with no leading
  zeroes, signs, or exponent notation.
- `hash`: exactly 64 hexadecimal characters, emitted lowercase. Use the
  transaction result-pair hash, including the outer hash of fee-bump
  transactions; do not substitute the artifact digest or inner hash.
- `account`: canonical uppercase, checksum-valid Stellar G or M StrKey.
  Preserve a muxed account's complete identifier, not just the underlying G
  address.
- `contract`: canonical uppercase, checksum-valid C StrKey.
- `position`: the zero-based application transaction index in the ledger, an unsigned 32-bit integer. Its transaction hash must match `hash`.
- `event`: the zero-based original committed event index in the transaction, an unsigned 32-bit integer; never renumber after filtering by emitter. Diagnostics use a different index and cannot use this route.
- `type`: exactly `native`, `credit`, `pool`, or `contract` for asset
  detail URLs. The type is part of the identity and is never inferred.
- `code`: an issued asset's exact case-sensitive alphanumeric code, 1–12
  characters. Emit only for `credit`, alongside a checksum-valid G issuer.
  Codes of length 1–4 use the alphanum4 encoding, and 5–12 use alphanum12.
  Do not confuse issued `XLM` with native XLM.
- `pool-id`: exactly 64 lowercase hexadecimal characters, representing
  a liquidity-pool share asset; never infer its reserve assets from the ID.
- `id`: the complete lowercase pool ID for `pool`, or the canonical
  checksum-valid C StrKey for `contract`. Emit no `id` for `native` or
  `credit`. A contract-associated asset is not proof of token deployment.
- `sha256`: exactly 64 lowercase hexadecimal characters identifying the exact recorded artifact or verification report bytes; a digest alone is not an attestation. In a content-addressed artifact URL, it is the SHA-256 of the original compressed bytes, not a manifest, transaction, or ledger hash. The reset scopes an observation of those bytes.
- `type`: one of `artifact`, `manifest`, `checkpoint`, `ledger-sequences`, or `header-hash`; it identifies the kind of claim, not the verification outcome.
- `encoded-key`: the percent-encoded exact reset-relative Galexie object
  key, including partition (if any), original case, and compression suffix.
  Apply the existing batch bounds and reverse-sequence validation.

Reject malformed dates, out-of-range ledger numbers, wrong identifier types,
duplicate fields, and ambiguous detail fragments. Do not silently broaden a
lookup to another reset. A valid URL may refer to missing or not-yet-imported
data: distinguish unavailable coverage from a searched scope with no match.
Preserve conflicting source observations and their provenance; never choose
one solely because it was imported more recently.

## Lookup and import-status semantics

A published import-coverage snapshot reports which reset-qualified ledger
ranges have been imported. It is not an inventory of every transaction or an
assertion that a particular index file is loaded. Permanent record links must
not turn a missing local observation into a global 404 claim.

- **Not yet imported in published coverage:** the coverage snapshot loaded
  successfully, but the reset-qualified ledger is outside its imported ranges.
  The snapshot can become stale; this describes the published snapshot only.
- **Imported but unresolved:** the ledger is covered, but matching indexed
  data has not been examined. Prompt readers to load the relevant indexes.
- **Absent within selected imported coverage:** a matching indexed ledger has
  been examined, and its transaction hash list does not include the requested
  transaction. This is limited to selected observations, not all archive
  copies or conflicting sources.
- **Unknown:** the coverage snapshot is missing or invalid, and no matching
  indexed ledger was examined. Do not infer non-import or absence.
- **Found:** a matching local index observation exists regardless of whether
  a potentially stale coverage snapshot includes it.

A ledger missing from loaded indexes is never conclusively absent merely
because its sequence is in an imported range; the corresponding index may
not have been selected. All statuses retain the URL's reset and ledger
identity, and do not redirect missing records to another reset.

## Incremental historical imports

Additional batches, gaps filled in existing reset histories, and newly
discovered resets must extend published coverage without replacing earlier
record identities. Keep existing reset-qualified paths, transaction hashes,
and original source-object keys unchanged. A new index publication must
retain earlier independently pinned source observations and their digests;
an observation from another reset cannot replace an existing record even
when its ledger number and transaction hash match. Navigation to newly
available adjacent ledgers and additional history observations may change,
but the original permalink must continue to identify the same record.

The incremental-import regression rebuilds indexes from an expanded pin
catalog and checks previously published ledger, transaction, and source
batch URLs against both the original and expanded index sets.

## Examples

These are syntactically valid illustrations, not claims of archived records.

- `ledger.html#reset=2025-06-18&ledger=2`
- `transaction.html#reset=2025-06-18&ledger=2&hash=abababababababababababababababababababababababababababababababab`
- `account.html#reset=2025-06-18&account=GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF`
- `account.html#reset=2025-06-18&account=MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB5IG`
- `contract.html#reset=2025-06-18&contract=CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4`
- `contract-event.html#reset=2025-06-18&ledger=2&hash=abababababababababababababababababababababababababababababababab&position=0&event=0`
- `asset.html#reset=2025-06-18&type=native`
- `asset.html#reset=2025-06-18&type=credit&code=XLM&issuer=GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF`
- `asset.html#reset=2025-06-18&type=pool&id=abababababababababababababababababababababababababababababababab`
- `asset.html#reset=2025-06-18&type=contract&id=CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4`
- `artifact.html#reset=2025-06-18&sha256=abababababababababababababababababababababababababababababababab`
- `downloads.html?reset=2025-06-18&key=FFFFFFFF--0-63%2FFFFFFFFD--2-3.xdr.zst`
- `provenance.html#reset=2025-06-18&key=FFFFFFFF--0-63%2FFFFFFFFD--2-3.xdr.zst&digest=abababababababababababababababababababababababababababababababab`
- `verification.html#reset=2025-06-18&ledger=2&type=checkpoint&digest=abababababababababababababababababababababababababababababababab`

Changing only the reset date changes the historical scope, even when the
ledger sequence, transaction hash, address, or relative object key is equal.

## Extending the contract

The following identity requirements apply to additional permanent detail routes.
Except for contract events (implemented above), they are not implemented URLs. Assign concrete paths and add compatibility
tests before publishing them.

| Resource | Required identity |
| --- | --- |
| Reset | Reset date |
| Transaction occurrence | Reset date, ledger sequence, zero-based application index; hash as a consistency check |
| Operation | Transaction occurrence identity, zero-based envelope operation index |
| Contract event | Implemented above: transaction occurrence identity, original event index (not filtered display position) |
| Diagnostic event | Transaction occurrence identity, original diagnostic index, distinct from contract events |


The asset URLs above identify an exact type and reset-scoped asset, not a
balance, activity event, asset existence, or the associated SAC. Preserve
their canonical field order and case-sensitive identifiers. Do not merge a
pool-share asset into its reserve assets or treat an arbitrary contract
address as a classic issued asset.

A content-addressed artifact URL is a digest lookup within a Testnet reset.
It is independent of a source object name, and does not guarantee hosted bytes,
upstream retention, independent verification, or consensus authenticity. With
local indexes, preserve every matching source observation rather than choosing
the newest. The artifact detail page never silently fetches a source object.

The current transaction hash URL is a lookup, not an application-index
identifier. If multiple observations or occurrences match, retain the
ambiguity instead of claiming a unique occurrence. An eventual occurrence URL
must not change the meaning of the existing lookup. Similarly, account and
contract URLs identify reset-scoped history, not state at a particular ledger;
a future state-at-ledger URL must include its ledger boundary.

The provenance and verification reference pages are now implemented as offline
identity resolvers. They do not retrieve hosted evidence, verify a stored digest,
or assert a passing cryptographic or consensus check. Verification links with no
digest are method-scoped lookups rather than unique report identifiers. The
underlying artifact and verification report must be inspected independently.

## Public API record identifiers

Public JSON record identifiers use the same canonical, origin-independent
relative references as the website. The shared browser module
`web/public-api-identifiers.mjs` provides `publicRecordId(kind, reference)`
and `parsePublicRecordId(kind, id)`. For example, ledger ID
`ledger.html#reset=2025-06-18&ledger=2` identifies exactly the same
reset-scoped ledger as that website link. Supported kinds are `ledger`,
`transaction`, `operation`, `account`, `contract`, `asset`, and
`source-object`. The source-object kind uses the stable
`downloads.html?reset=...&key=...` reference. Its
`record_id` is now included in the existing read-only source inventory API's
object entries; no new hosted record-resolution endpoint is implied.

Use the complete canonical reference as the machine-readable ID, not a
database primary key, unqualified hash, scan ID, pagination cursor, or signed
storage URL. The transaction ID remains a reset-and-ledger-qualified hash
lookup, which may match multiple occurrences; it is not a unique transaction
application ID. An operation ID includes the zero-based transaction and
operation positions. Account and contract IDs describe reset-scoped history,
not immutable state at a particular ledger. The asset type, including native
versus issued assets, is part of its identity.

API clients must preserve the exact identifier string and record kind.
Invalid or noncanonical encodings, unknown kinds, and ambiguous repeated
fields are rejected. Adding an API representation does not establish that
its record has been imported, verified, or retained.

## Compatibility and retention

Keep existing paths, parameter names, identifier semantics, and fragment
parsing supported indefinitely. The historical download route remains
`/downloads.html?reset={reset}&key={encoded-key}` at the explorer origin,
including when newer views live beneath nested paths. When sharing from an
existing downloads.html page on a mounted static deployment, preserve that
page's path. Existing links with
valid query fields in either order remain readable, preserving the original
partition, case, and `.xdr.zst` or `.xdr.zstd` suffix.
New routes may be additive; if a route moves,
retain an old-path handler that carries the complete identity, including the
fragment, to the equivalent route. Do not redirect to a generic home page,
another reset, or live RPC. HTTP redirects alone cannot inspect fragments.
Keep public historical download references separate from temporary storage
URLs. Permanent references contain only the application-owned route and
canonical record identity. A gateway may resolve that identity to an approved
published object and create a short-lived, provider-specific signed download URL
at request time. Deliver that URL only as an ephemeral response, never as a
bookmark, index identifier, manifest reference, redirect target stored for later,
or archived record field. Changing buckets, providers, signing keys, or expiry
must not change the permanent reference. Do not sign private ingestion objects
or expose their storage locations. The static download page retains the original anonymous Galexie source link and
also offers a separate retained download route. That route validates the same
reset-qualified key, selects only independently verified published copies from
a trusted index, and never falls back to the upstream source. It responds 400
for malformed references, 404 for unpublished objects, and 503 when publication
metadata or the configured public destination is unavailable. It does not
implement a signed gateway.
An upstream object may disappear or change, so independently pinned digests
and retained bytes remain necessary.

A ledger-number search across multiple resets is discovery, not a permanent
ledger identity. When selected indexes contain that number in several resets,
show candidate reset dates and require the reader to select one before sharing
a canonical ledger URL. If only one reset is represented, its full reset-qualified
URL may be offered; missing coverage is not a match. Overlapping observations
within one reset remain distinct.

Search, listing filters, and cursors are navigation state rather than durable
record identifiers. Local index selection is not encoded into these URLs:
opening a link in a fresh browser may require loading the relevant indexes.
The static deployment does not currently provide hosted record resolution.
Future hosted resolution must preserve the original identifiers and report
missing data explicitly.

The reference builders and parsers in `web/` implement the existing forms.
The URL specification regression test runs with the existing Archive
integrity web suite. See also [reset-scoped identifiers](../reset/scoped-identifiers.md)
and [transaction schema](../transaction-schema.md).

## Canonical URL redirects

The browser normalizes an equivalent, unambiguous published detail URL to the
specified fragment order and identifier spelling using `history.replaceState`.
For example, `ledger.html#ledger=002&reset=2025-06-18` becomes
`ledger.html#reset=2025-06-18&ledger=2`, and uppercase transaction hashes
become lowercase. The reset, full account/contract identifier, and transaction
hash are never dropped. Download query parameters are reordered and encoded
once, preserving the exact source key. Canonical references are unchanged.

This is client-side canonicalization, not a cross-origin HTTP redirect: HTTP
servers never receive fragments. Duplicate or unknown parameters, invalid
identifiers, malformed encoding, and mixed query/fragment identities are not
redirected. They remain subject to the existing invalid-reference handling.
No normalization redirects to a different reset, to the current network, or to
the explorer home page. The browser replaces its current history entry without
reloading a selected local index.

## Research citations

The detail pages and source batch page offer selectable plain-text citations
with the published reset-qualified URL and UTC access date. Ledger,
transaction, and operation index observations also offer separate citations
with the recorded artifact digest and validated original source object when
available. A digest copied from an index is not independent verification.
The reference-only citations do not assert that a record exists or is hosted.
For account and contract history, retain the particular observation evidence
separately when citing a specific finding. Citation text deliberately excludes
local paths, arbitrary index source URIs, temporary URLs, and browser origins.

## Production acceptance

The Browser regression workflow opens pinned historical URLs against the local
static site. Public interface smoke runs the same browser test against both
published HTTPS origins, using a fresh browser context for each reference.
It requires an HTTP 200 document, the exact original URL after direct navigation
and reload, and route-specific rendered identity (including asset fields,
provenance and evidence values, and the encoded historical download key).
It exercises two reset scopes, including identical ledger and hash values, and
checks the retained download link without following it.

This checks public URL resolution, not whether a synthetic example has been
imported, whether a retained artifact is published, or whether its bytes are
authentic. The retained download gateway and local index lookup have separate
regression suites; a valid reference can still legitimately report unavailable
coverage or an unpublished object.
