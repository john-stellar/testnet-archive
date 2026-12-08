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

## Examples

These are syntactically valid illustrations, not claims of archived records.

- `ledger.html#reset=2025-06-18&ledger=2`
- `transaction.html#reset=2025-06-18&ledger=2&hash=abababababababababababababababababababababababababababababababab`
- `account.html#reset=2025-06-18&account=GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF`
- `account.html#reset=2025-06-18&account=MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB5IG`
- `contract.html#reset=2025-06-18&contract=CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4`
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
| Asset | Reset date, asset kind, exact asset code and issuer for issued assets; distinct native asset identity |
| Verification evidence | Reset-qualified record or source identity, evidence type and immutable digest where applicable |

The current transaction hash URL is a lookup, not an application-index
identifier. If multiple observations or occurrences match, retain the
ambiguity instead of claiming a unique occurrence. An eventual occurrence URL
must not change the meaning of the existing lookup. Similarly, account and
contract URLs identify reset-scoped history, not state at a particular ledger;
a future state-at-ledger URL must include its ledger boundary.

## Compatibility and retention

Keep existing paths, parameter names, identifier semantics, and fragment
parsing supported indefinitely. New routes may be additive; if a route moves,
retain an old-path handler that carries the complete identity, including the
fragment, to the equivalent route. Do not redirect to a generic home page,
another reset, or live RPC. HTTP redirects alone cannot inspect fragments.
Keep public historical download references separate from temporary storage
URLs; an upstream object may disappear or change, so independently pinned
digests and retained bytes remain necessary.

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
