# Browse and search the public archive

Start at the [Testnet archive](https://testnet.wooten.link/). You do not need
an account to read public archive data. This is historical Stellar Testnet,
not Mainnet or a live network explorer. Each reset starts a separate history:
the same ledger number or transaction hash can occur in multiple resets.

## Start with coverage

Open [Resets](../../web/resets.html) to distinguish imported resets from
observed upstream reset prefixes. [Ledger coverage](../../web/coverage.html)
compares published imported ranges with dated upstream listings. Check the
reset date, observation time, and coverage before looking for a record.
A listed source range is not necessarily imported, and a missing or stale
snapshot is not evidence of zero records. The terminal ledger of a reset
may be unknown. The [service status](../../web/status.html) page provides
additional availability context.

## Browse the hosted records

If the operator has deployed the public read-only service, open `/records`
on that service's origin. The HTML index links to ledger, transaction, and
operation lists. Choose a reset filter if you know the reset, follow the
next-page links (25 records per page), and open the record links to inspect
the retained data. No local index files or JavaScript are needed for this
HTML service.

A detail URL such as `/records/ledgers/2025-06-18/2` identifies a ledger by
reset and sequence. Transaction and operation detail URLs also include
zero-based positions. These examples describe URL shapes, not guaranteed
retained records. See the [record page contract](record-pages.md).

The static explorer is separate from this service. Its Ledgers,
Transactions, Operations, and Contracts pages currently use downloaded
local indexes. Accounts and Assets do not yet have hosted index listings
on the static site. Do not interpret those placeholders as empty history.

## Search the hosted archive

Use the operator's public API origin (not automatically the static site).
The [search API](search-api.md) accepts exact identifiers, not arbitrary
keywords or partial addresses:

| Search for | Example query |
| --- | --- |
| Ledger sequence | `2` |
| Transaction hash | `abababababababababababababababababababababababababababababababab` |
| Account | Full checksum-valid uppercase G or M address |
| Contract | Full checksum-valid uppercase C address |
| Asset | `native`, or a canonical issued, pool, or contract asset key |

For example, append `/api/v1/search?q=2&reset=2025-06-18` to the API
origin. The reset is optional; leave it out to search across retained
resets, and keep each result's `reset_date` when following up. G addresses
match underlying account references; M addresses match the exact muxed
identity. Transaction hashes are case-insensitive; asset keys are
case-sensitive. Encode the query value as a URL parameter, especially
when using asset keys.

Results contain reset-qualified ledger sequences and, where applicable,
zero-based transaction positions. The default page size is 25; use the
returned `next_cursor` with the same query, reset, and route to continue.
A null cursor ends the results. Backfills between requests can change
the observed set. Typed routes and the detailed response contract are
described in the search API documentation; see also [API examples](api-examples.md).

## Search and browse local indexes in the static explorer

The homepage's Search the archive field opens
[Search local indexes](../../web/search.html) with the entered identifier
in the URL fragment. It does not query the hosted database. Obtain the
relevant saved export and matching manifest, then generate an index using
the existing CLI:

```sh
python3 tools/search-index.py batch.xdr.zst batch.xdr.zst.backref.json > batch.search.json
```

Replace these example filenames with your actual saved files. In the
browser, select the JSON indexes (up to 100 files, 32 MiB each, and
128 MiB total), enter a ledger sequence from 2 to 4294967295, full
transaction hash, or checksum-valid G, M, or C address, optionally choose
a reset date, and select Search. Older indexes may require regeneration
for address or other newer metadata fields. Selected files stay in the
browser.

For more targeted browsing, use:

- [Ledgers](../../web/ledgers.html): select indexes, optionally filter by
  reset, sequence, UTC close-time range, or protocol version, then choose
  Browse historical ledgers.
- [Transactions](../../web/transactions.html): select indexes and an
  optional reset or full hash; leave the hash blank to browse.
- [Operations](../../web/operations.html): select indexes and optionally
  filter by reset, type, account, or asset activity. Submitted operations
  are not necessarily committed effects.
- [Contracts](../../web/contracts.html): select indexes, enter a C
  address, and optionally restrict to one reset.

### Capture and open a contract archive

From the repository root, after installing `requirements.txt`, run:

```sh
python3 tools/contract/capture.py CONTRACT_ID --reset YYYY-MM-DD --archive-root /path/to/retained/archive --out contract.zip
```

Supply the exact reset prefix. The retained capture scans original ledger XDR,
checks source manifests, reconstructs contract activity, and replays storage
from the latest contiguous retained range. Alternatively, repeat
`--batch ARTIFACT MANIFEST` for explicitly selected source pairs.
No external explorer is required. Missing ranges limit the completeness of
the replay, and absent Wasm is reported rather than invented.

Use `--stellar-expert` instead of the retained-source options only to opt
into the older external discovery and observation workflow.

In **Contracts**, choose the ZIP and select **Search contract activity**.
The page fills in the contract and reset and displays the snapshot and indexed
activity without uploading the file. Saved ZIPs work after the sources go
offline. See [historical contract state](../historical/contract-state.md)
for the replay and evidence limitations.

Use Previous page and Next page where provided. Separate observations
from overlapping sources are intentionally retained. Missing fields in
older indexes may require regeneration rather than implying zero activity.

## Share and interpret results

Preserve the full reset-qualified record URL (including its fragment when
present), not just a ledger number or hash. For example,
`ledger.html#reset=2025-06-18&ledger=2` is a permanent lookup reference,
not proof that a record is available. See the
[permanent URL specification](../permanent/url-specification.md).

An empty hosted search means no match in the queried retained data;
an empty local search means no match in the selected indexes. Neither
establishes absence from the complete Testnet history. A hosted detail
404 means no matching retained record, a search 400 means invalid input
or cursor, and a 503 means the backing service is unavailable. Retry
unavailable requests later rather than treating them as empty results.
Check published coverage and select the correct reset before concluding
that a record has not been imported.

[Historical downloads](../../web/downloads.html) identifies original
source exports; use the exact reset and source key. Source availability,
import coverage, byte integrity, and consensus authenticity are separate
claims. Search matches and permanent references are not cryptographic
proof. Consult the record's provenance and verification evidence before
relying on it for research.

### Published contract packages

The static explorer discovers explicitly published, reset-qualified contract packages from `web/contract-archives.json`. A package is served at `web/contract-archives/<reset>/<contract>.zip`; the catalog records its exact byte length. Search by C address without selecting files to discover available reset-specific packages. Opening a permanent contract URL loads its snapshot and activity automatically, with local index selection still supported. The published package may preserve dated StellarExpert observations alongside original XDR and derived indexes; the browser validates package structure and identity, not independent consensus authenticity. A missing catalog entry is not proof of historical absence. The catalog is not an exhaustive index of PostgreSQL imports.

Only publish explicitly approved public packages. The initial package is the existing committed historical evidence blob, unchanged. Further publication requires updating the catalog and serving the corresponding package. Do not expose staging or private storage. The three pages permit same-origin connections only; other offline pages retain their existing policy.
