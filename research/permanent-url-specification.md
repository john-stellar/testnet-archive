# Permanent archive URL specification

Status: v1 compatibility contract for published references. The archive is
Stellar Testnet only. A reference identifies a historical record or lookup
scope; it is not proof that data exists, is hosted, or is authentic.

## Published URL forms

Resolve the following relative URLs against the HTTPS explorer root
(`https://testnet-archive-web.vercel.app/` at the time of writing). The
same paths work on a local static server. The site origin can change, but
published links must continue to resolve at their old origin, or migrate to
the corresponding reference without changing its identity.

| Resource | Canonical relative URL |
| --- | --- |
| Ledger | `ledger.html#reset={reset}&ledger={ledger}` |
| Transaction lookup | `transaction.html#reset={reset}&ledger={ledger}&hash={hash}` |
| Account history | `account.html#reset={reset}&account={account}` |
| Contract history | `contract.html#reset={reset}&contract={contract}` |
| Native XLM | `asset.html#reset={reset}&type=native` |
| Issued asset | `asset.html#reset={reset}&type=credit&code={code}&issuer={issuer}` |
| Liquidity-pool shares | `asset.html#reset={reset}&type=pool&id={pool-id}` |
| Contract-associated asset | `asset.html#reset={reset}&type=contract&id={contract}` |
| Source batch | `downloads.html?reset={reset}&key={encoded-key}` |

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
- `encoded-key`: the percent-encoded exact reset-relative Galexie object
  key, including partition (if any), original case, and compression suffix.
  Apply the existing batch bounds and reverse-sequence validation.

Reject malformed dates, out-of-range ledger numbers, wrong identifier types,
duplicate fields, and ambiguous detail fragments. Do not silently broaden a
lookup to another reset. A valid URL may refer to missing or not-yet-imported
data: distinguish unavailable coverage from a searched scope with no match.
Preserve conflicting source observations and their provenance; never choose
one solely because it was imported more recently.

## Examples

These are syntactically valid illustrations, not claims of archived records.

- `ledger.html#reset=2025-06-18&ledger=2`
- `transaction.html#reset=2025-06-18&ledger=2&hash=abababababababababababababababababababababababababababababababab`
- `account.html#reset=2025-06-18&account=GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF`
- `account.html#reset=2025-06-18&account=MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB5IG`
- `contract.html#reset=2025-06-18&contract=CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4`
- `asset.html#reset=2025-06-18&type=native`
- `asset.html#reset=2025-06-18&type=credit&code=XLM&issuer=GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF`
- `asset.html#reset=2025-06-18&type=pool&id=abababababababababababababababababababababababababababababababab`
- `asset.html#reset=2025-06-18&type=contract&id=CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4`
- `downloads.html?reset=2025-06-18&key=FFFFFFFF--0-63%2FFFFFFFFD--2-3.xdr.zst`

Changing only the reset date changes the historical scope, even when the
ledger sequence, transaction hash, address, or relative object key is equal.

## Extending the contract

The following identity requirements apply to future permanent detail routes.
They are not implemented URLs. Assign concrete paths and add compatibility
tests before publishing them.

| Resource | Required identity |
| --- | --- |
| Reset | Reset date |
| Transaction occurrence | Reset date, ledger sequence, zero-based application index; hash as a consistency check |
| Operation | Transaction occurrence identity, zero-based envelope operation index |
| Contract event | Transaction occurrence identity, original event index (not filtered display position) |
| Diagnostic event | Transaction occurrence identity, original diagnostic index, distinct from contract events |
| Verification evidence | Reset-qualified record or source identity, evidence type and immutable digest where applicable |

The asset URLs above identify an exact type and reset-scoped asset, not a
balance, activity event, asset existence, or the associated SAC. Preserve
their canonical field order and case-sensitive identifiers. Do not merge a
pool-share asset into its reserve assets or treat an arbitrary contract
address as a classic issued asset.

The current transaction hash URL is a lookup, not an application-index
identifier. If multiple observations or occurrences match, retain the
ambiguity instead of claiming a unique occurrence. An eventual occurrence URL
must not change the meaning of the existing lookup. Similarly, account and
contract URLs identify reset-scoped history, not state at a particular ledger;
a future state-at-ledger URL must include its ledger boundary.

## Compatibility and retention

Keep existing paths, parameter names, identifier semantics, and fragment
parsing supported indefinitely. The historical download route remains
`/downloads.html?reset={reset}&key={encoded-key}` at the explorer origin,
including when newer views live beneath nested paths. Existing links with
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
or expose their storage locations. The present static download page links to
the anonymous public Galexie source; it does not implement a signed gateway.
An upstream object may disappear or change, so independently pinned digests
and retained bytes remain necessary.

Search, listing filters, and cursors are navigation state rather than durable
record identifiers. Local index selection is not encoded into these URLs:
opening a link in a fresh browser may require loading the relevant indexes.
The static deployment does not currently provide hosted record resolution.
Future hosted resolution must preserve the original identifiers and report
missing data explicitly.

The reference builders and parsers in `web/` implement the existing forms.
The URL specification regression test runs with the existing Archive
integrity web suite. See also [reset-scoped identifiers](reset-scoped-identifiers.md)
and [transaction schema](transaction-schema.md).
