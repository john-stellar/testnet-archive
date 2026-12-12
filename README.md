# Stellar Testnet archive

Explore and preserve Stellar Testnet history across network resets. The archive
is designed as a hosted, read-only historical explorer backed by retained
Galexie exports, reset-qualified indexes, and independently verifiable evidence.
It also includes collection, ingestion, publication, and offline verification
tools for archive operators and researchers.

Start at the [public archive explorer](https://testnet.wooten.link/). No account
or local export is needed to browse the public interface.

## Explore the historical archive

- [Reset history](https://testnet.wooten.link/resets.html) and
  [ledger coverage](https://testnet.wooten.link/coverage.html): discover reset
  periods and distinguish upstream observations from published imports.
- [Ledgers](https://testnet.wooten.link/ledgers.html),
  [transactions](https://testnet.wooten.link/transactions.html),
  [operations](https://testnet.wooten.link/operations.html),
  [accounts](https://testnet.wooten.link/accounts.html),
  [assets](https://testnet.wooten.link/assets.html), and
  [contracts](https://testnet.wooten.link/contracts.html): browse historical
  record interfaces, subject to available published data.
- [Historical downloads](https://testnet.wooten.link/downloads.html): resolve
  original source references; retained copies use a separate publication path.
- [Provenance](https://testnet.wooten.link/provenance.html) and
  [verification](https://testnet.wooten.link/verification.html): understand
  evidence and its limits.
- [Service status](https://testnet.wooten.link/status.html): inspect service
  availability separately from historical coverage.

Every historical record belongs to a specific reset. Ledger sequences can
repeat across resets, so use reset-qualified identifiers and
[permanent archive URLs](research/permanent/url-specification.md) when citing
records. Preserve the exact reset and source key when sharing artifact links.

### What is available today?

The existing Vercel deployment serves the static explorer and permanent
download gateway. The repository implements a separate read-only catalog API,
PostgreSQL-backed historical indexes, persistent import workers, and a
publication origin, but their presence in Git does not establish that they are
provisioned, populated, or publicly reachable. The static explorer currently
publishes upstream references and displays published snapshots when available;
it is not itself an independently hosted ledger mirror. Hosted record search
requires a configured catalog service; the browser's local search remains
available for downloaded indexes. The [server-rendered record pages](research/public/record-pages.md)
are served by the separate catalog service when configured.

Source-listed, retained, imported, publicly published, and independently
verified history are different states. Missing or unavailable data is not an
empty archive, and an absent source listing is not proof that a ledger never
existed. Byte integrity and decoded sequence consistency do not by themselves
establish consensus authenticity. Inspect the coverage and evidence for the
specific reset and record before relying on historical claims.

### For developers and operators

- [Public API contract](research/public/rest-api.md) and
  [OpenAPI specification](web/openapi.json): read-only discovery and historical
  queries, pagination, and error semantics.
- [Infrastructure and service boundaries](deploy/README.md): deployment
  responsibilities, data flow, and separation of public and administrative
  services.
- [Local development bootstrap](deploy/development/README.md): isolated
  development and offline tests without production credentials.
- [Archive recovery](research/backup-recovery.md): preserve original bytes,
  manifests, and independently retained pins.

## Security reporting

Report suspected vulnerabilities privately using the [security policy](SECURITY.md), not through public issue details.

## Browser interface

See the [public browsing and searching guide](research/public/browsing-and-searching.md) for reset selection, hosted record browsing, API searches, local indexes, and interpreting historical coverage.

Open the [public browser interface](https://testnet.wooten.link/) over HTTPS. The existing Vercel project serves the static `web/` directory from `main` and the separate permanent-download gateway; no local archive data or backend credentials are required for public browsing. The homepage presents a dated upstream reset inventory, previously observed historical export references, and the published archive reset count without requiring local files or an account. Use Historical downloads for original source links, and Local tools for private manifest capture, verification, and collection inspection. Files selected in the local tools are processed in the browser, not uploaded to the hosting provider.

The [public API OpenAPI specification](https://testnet.wooten.link/openapi.json) is published alongside the static explorer (also available in [the repository](web/openapi.json)). It describes the separately deployed read-only v1 catalog service; use your operator's API base URL, or follow the [local service instructions](research/source/inventory-api.md). The static host does not run the API backend.

The [service status page](https://testnet.wooten.link/status.html) links to [historical ledger coverage](https://testnet.wooten.link/coverage.html). Status is distinct from imported or source-listed history. Publish a same-origin `web/service-status.json` from actual service monitoring observations, using this exact public schema (illustrative only, not a published observation):

```json
{
  "schema": "stellar-testnet-service-status-v1",
  "observed_at_utc": "2026-01-01T00:00:00Z",
  "services": {
    "explorer": "unknown",
    "catalog_api": "unknown",
    "retained_downloads": "unknown"
  }
}
```

Use only `operational`, `degraded`, `unavailable`, or `unknown` for each service. Publish observations atomically, at least every 30 minutes when monitoring is configured; use unknown for unconfigured or unobserved services, and do not include private endpoints, credentials, or diagnostic details. A missing, invalid, future-dated, or older-than-30-minute observation leaves current service states unknown. The static explorer does not run the backend or the monitor; publishing the observation is the operator's responsibility. Do not infer historical coverage from availability.

The Public interface smoke workflow checks the production HTML, JavaScript modules, and stylesheet over HTTPS on both the permanent domain and legacy Vercel hostname. See the [production HTTPS and domain runbook](deploy/README.md#production-https-and-permanent-domain). It checks availability and asset delivery, not consensus verification or the identity of a particular deployed commit.

To use the interface without the public host, run a local static server from the repository root:

```sh
python3 -m http.server 8000 --bind 127.0.0.1 --directory web
```

Open http://127.0.0.1:8000 in your browser, then choose Local tools. Create or verify a manifest using local files, download the JSON, and copy the hashes for independent storage. After successful verification, download the standalone JSON verification report or a byte-verification ZIP containing the exact selected export (as `artifact.bin`), manifest, and the same report. The browser ZIP does not establish XDR decoding, sequence coverage, source authenticity, or consensus authenticity, and is not the CLI's decoded-sequence evidence format. There are no third-party scripts or uploads. The landing page reads only same-origin public archive snapshots, including the catalog, record totals, ledger timestamp summary, and recent import feed; local tools continue to process files without uploading them. The browser uses Web Crypto and caps artifacts at 128 MiB and manifests at 256 KiB; use the streaming Python CLI for larger exports. The UI uses the same v1 schema and rejects ambiguous duplicate JSON keys. Its timestamp parser accepts standard UTC ISO timestamps from the CLI and browser.

### Archived reset count

The landing page counts distinct reset dates in `web/archive-catalog.json`. Its `resets` array lists dates with at least one imported batch in the published archive, not merely prefixes discovered upstream or manifests selected locally. The checked-in initial catalog is empty; published imports must be reflected by the archive publisher. The publishing/import process must update this catalog when retained history becomes publicly available. An empty catalog displays zero; an inaccessible or invalid catalog displays `Unavailable` rather than implying no history. The count does not establish full reset coverage or consensus authenticity.

### Imported archive totals

The homepage displays the total number of imported ledgers, transactions, operations, and contract events from the same-origin `web/archive-summary.json` snapshot. The checked-in initial snapshot explicitly marks totals as unpublished rather than inventing zero counts. A configured hosted import database is separate from the static deployment.

The PostgreSQL ingestion writer updates persisted counts atomically with each batch. Run `python tools/ledger/ingestion.py --summary` to export a consistent snapshot, then atomically publish it on the host after successful imports (see [transactional ingestion](research/transactional-ingestion.md)), with schema `stellar-testnet-import-totals-v1`, an ISO UTC `as_of` timestamp, and a `totals` object containing nonnegative safe integers for `ledgers`, `transactions`, `operations`, and `contract_events`. Count persisted records across all resets, using reset-qualified identities so retries do not inflate counts. A real zero is valid; unknown or incomplete totals must not be represented as zero. Publish the snapshot atomically with respect to the imported counts; the UI displays its timestamp and never derives totals from public source ranges or local manifest claims.

### Recently imported ledgers and transactions

On the archive publisher's host, generate a bounded recent-activity feed from
the saved public batch artifacts and their corresponding manifests:

```sh
python3 tools/search-index.py --recent batch.xdr.zst batch.backref.json \
  other.xdr.zst other.backref.json > recent-imports.json
```

Publish the successful output as `recent-imports.json` beside the deployed homepage
(static `web/` root). Include the latest collected batches across resets, including
late-arriving older-reset captures. Generate to a temporary file and replace the
published feed only after successful completion; refresh it when new captures
are published. Do not commit the generated data or any backup files. The repository
does not provision a hosted archive or automatically publish the operator's local
captures.

The feed contains up to ten unique reset-qualified ledgers and ten transactions,
ordered by recorded manifest capture time (not ledger close time), with later
ledger sequences first within a batch. Transaction results include failed
transactions. Byte and decoded sequence checks precede publication; this does not
prove consensus authenticity or independently authenticate capture timestamps.
The browser shows unavailable data separately from an empty published feed and
does not fall back to invented examples or live RPC data.

### Publish archived ledger timestamps

Generate a small public JSON summary from the persistent archive's retained batches:

```bash
python3 tools/testnet/archive.py timestamps ./backups > archive-timestamps.json.tmp &&
  mv archive-timestamps.json.tmp web/archive-timestamps.json
```

Deploy the resulting `archive-timestamps.json` alongside the homepage and other public archive snapshots as part of the same archive snapshot. Regenerate it after imports; do not commit backups or synthetic timestamp values. The command validates saved artifact bytes and decodes every ledger in sequence, then reports the earliest and latest actual SCP close times (Unix seconds) across all reset dates. It refuses to publish partial results if any backup fails audit. An empty audited archive reports two null values; a missing or invalid summary displays “Unavailable.” The displayed UTC bounds are not reset dates, file modification dates, or evidence of continuous coverage or consensus authenticity. The summary is not independently pinned.

### Search archived ledgers and transactions

Generate a portable index for each saved batch:

```sh
python3 tools/search-index.py batch.xdr.zst batch.xdr.zst.backref.json > batch.search.json
```

Open the browser workspace's search page and select the generated JSON indexes. Search by a decimal ledger sequence (2 through 4294967295) or the full 64-character hexadecimal transaction hash (case-insensitive). Results identify the reset date, ledger sequence, source, and artifact digest; the same sequence or hash can occur in different resets. Empty ledgers are searchable by sequence. Ledger details include the complete decoded header (XDR field names, integers as exact decimal strings, and opaque bytes as hexadecimal) and the original canonical LedgerHeader XDR in Base64 for each index observation. Older indexes omit these fields; regenerate them from retained batches to view the header. Ledger and transaction details display the recorded artifact SHA-256 and the SHA-256 of the exact manifest bytes parsed during index generation. Older indexes may omit the manifest digest; regenerate from the retained artifact and manifest to obtain it. The browser displays these observations without independently verifying their correspondence or authenticity. Transaction hashes are taken from the decoded ledger's transaction result pairs (including failed transactions), not the compressed file's digest. Ledger details also display submitted operation counts (including failed transactions and fee-bump inner operations) and recorded non-diagnostic event counts from transaction metadata, separately for each index observation. Repeated event positions are counted separately. Optional `operation_count` and `event_count` fields distinguish actual recorded zero from unavailable counts in older or incomplete indexes; regenerate from retained XDR when available. A recorded event count describes only the metadata present, not proof of complete historical event coverage.

The exporter checks the artifact against its manifest and decodes all records in sequence before emitting an index. The browser validates the index format, but does not independently authenticate its contents. A missing result means only that the loaded indexes do not contain a match. Indexes stay local, and no live RPC or network request is made. Select up to 100 indexes of 32 MiB each and 128 MiB total; split the selection for larger archives. Do not commit generated indexes or backups.

To reconstruct all portable search records after index loss, use the offline [pinned search rebuild](research/search-rebuild.md).

### Public search API

The optional PostgreSQL-backed public API provides read-only search by ledger
sequence, transaction hash, canonical G/M/C address, or asset key, with
reset-qualified results and bounded cursor pagination. The primary route is
`/api/v1/search?q=...`; typed routes are also supported. These endpoints
require `TESTNET_ARCHIVE_PUBLIC_SEARCH_DSN` and a reader database role in the
API service's runtime environment. The static website does not automatically
host or proxy the API. An unconfigured database returns 503 rather than an
invented empty search. See the [public search API contract](research/public/search-api.md)
for routes, parameters, and response semantics.


### Permanent archive URLs

See the [permanent URL specification](research/permanent/url-specification.md) for reset-qualified historical links, canonical identifiers, and compatibility requirements. A valid reference does not imply that the corresponding record is hosted or verified.

### Permanent historical download references

Open [Historical data downloads](web/downloads.html) from the browser workspace. Enter the reset date and exact relative Galexie key from the inventory or a saved manifest. The page generates a shareable, reset-qualified `downloads.html?reset=...&key=...` reference and the direct anonymous HTTPS URL for the original compressed object. Keep the full key (including partition, case, and suffix); ledger numbers alone are ambiguous across resets.

Retained copies use a separate permanent `api/download?reset=...&key=...`
route. This route resolves through a public, independently verified publication
index, returns unavailable for unpublished objects, and never falls back to
upstream storage. Publishing the index and bytes is an operator task, not
proof of archive completeness or consensus authenticity.

These references do not expire or require signatures. Keep the page path and query parameter names stable when deploying the browser interface. The public object is still subject to upstream retention and modification: the static deployment does not itself provide an independent public mirror, and the links do not establish availability, immutable bytes, or consensus authenticity. Use the collector to retain original bytes and separately pin the artifact and manifest SHA-256. The page performs no background network requests or uploads.

### Hosted imported ledger coverage

The [coverage explorer](web/coverage.html) reads a same-origin `archive-coverage.json` snapshot without asking visitors to select local files. On the host that holds the saved archive, generate the snapshot after collection:

```sh
python3 tools/publish/coverage.py ./backups > coverage.tmp && mv coverage.tmp web/archive-coverage.json
```

Publish the generated JSON alongside the static web assets using the deployment process for the archive host. Update the reset dates in the published archive catalog from the same imported history. The snapshot contains only reset dates and merged inclusive ranges from byte- and decoded-sequence-checked batches, not local filenames, source URLs, or hashes. A failed audit exits nonzero and must not replace the previous snapshot. The generated file is ignored by Git; no live archive or database is provisioned by this repository. If the host has not published a valid snapshot, the explorer reports unavailable rather than zero imported ledgers. An explicitly empty snapshot is distinct. Coverage starts at ledger 2 within each reset, and the unknown tail is excluded from the denominator. This is a snapshot of retained archive data, not proof of database ingestion or consensus authenticity.

### Compare upstream and imported historical coverage

The public [coverage explorer](web/coverage.html) compares the independently published archive coverage snapshot with a compact, dated source listing. Generate the latter without credentials or downloading payloads:

```sh
python3 tools/publish/source-coverage.py > source-coverage.tmp && mv source-coverage.tmp web/source-coverage.json
```

Publish this file beside the existing `archive-coverage.json` using the archive host's deployment process. Refresh it periodically; failed scans must leave the previous file intact. The source snapshot contains UTC scan completion time and merged inclusive ranges for every listed reset, including empty prefixes. Neither generated file is committed. The comparison reports source-listed, imported, available-but-not-imported, and leading/internal unlisted ranges. If an entire reset is absent from a source scan, its upstream bounds are unknown, not a confirmed gap. A missing or malformed snapshot is not an empty snapshot. Unknown terminal ranges are never classified as missing; the snapshots need not represent the same instant and neither proves consensus authenticity.

## Historical state reconstruction limitations

Historical state is a read-only projection of retained ledger-close metadata
for a particular reset and closing ledger, not a snapshot of current Testnet.
An imported ledger or an indexed transaction does not by itself establish
complete state at that ledger.

- [Classic account state](research/historical/account-state.md) requires an
  observed account creation or an independently trusted complete baseline,
  followed by contiguous valid metadata through the target. It covers the
  account and its trustlines, offers, and data entries, not all assets or
  ledger entries associated with that account. An unanchored history cannot
  establish existence, deletion, or a balance.
- [Contract data state](research/historical/contract-state.md) can replay a
  contiguous suffix ending at the target, but only a replay starting at
  ledger 2 establishes complete history. Known liveness is additionally
  required for complete live state. Expired values are last recorded values;
  unknown TTL does not prove liveness or restorability. A partial replay
  cannot establish that an unobserved key is absent. Contract code and the
  hot archive are outside this projection.
- Missing records, unsupported metadata, and invalid records have distinct
  outcomes; see [historical field availability](research/historical/field-availability.md).
  Never substitute an empty result or zero balance for unknown state, combine
  records from different resets, or fill a historical gap using current RPC
  state. A later backfill can improve a partial contract replay, but cannot
  make an invalid chain trustworthy.
- Canonical XDR and matching header links check internal consistency, not
  independent authenticity of the input metadata. Retain the reset, target
  ledger, replay bounds, available provenance, and completeness indicators
  with any reported result. Neither private reconstruction reader is a
  hosted state endpoint or an independent consensus proof.

## Public API

The separately deployed [public REST API v1](research/public/rest-api.md) exposes reset discovery, coverage, source inventory, historical records, activity, search, and published evidence through bounded read-only requests. Use the configured catalog origin and start with `GET /api/v1` for endpoint discovery; the static explorer origin is not the catalog API. Unconfigured or unavailable storage is reported separately from a missing record.

See the [independent downloaded artifact digest acceptance procedure](research/public/downloaded-artifact-digests.md) for offline verification against retained reset-qualified pins.

See [example API requests in Python, JavaScript, and curl](research/public/api-examples.md) for the read-only catalog service, reset coverage, and source inventory pagination.

See the [public API compatibility and deprecation policy](research/public/api-compatibility.md) for versioning, supported contracts, and migration requirements.

## Deployment and infrastructure

See the [infrastructure and service boundaries](deploy/README.md) for the deployment map, service ownership, data flow, and trust boundaries.

See the [coordinated release runbook](deploy/README.md#release-ordering) for migration, API, worker, and frontend deployment gates.

See the [persistent worker deployment and maintenance runbook](deploy/systemd/README.md#deploy-the-persistent-ingestion-worker) for activation, monitoring, upgrades, and interrupted-job recovery.

## Hosted deployment environments

See the [production and staging deployment boundaries](deploy/environments.md) for independent hosted resources, credentials, and release acceptance. The existing production deployment is unchanged.

## Administrator authentication

The separate server-side administrator API uses a runtime-configured bearer credential and does not change anonymous access to the static explorer. See [administrator authentication and deployment](research/administrator/authentication.md) for provisioning, HTTPS requirements, and the authentication contract.

For routine collection, see the [administrator import workflow](research/imports/administrator-workflow.md), from selection and preflight through queued collection, ingestion, and publication checks.

For disputed historical imports, follow the [administrator conflict-resolution procedure](research/administrator/conflict-resolution.md) before retrying or recovering archived data.

## Local development

See the [contributor guidelines](CONTRIBUTING.md) for issue reporting, development, archive integrity, and pull request expectations.

Follow the [local development bootstrap](deploy/development/README.md) to select the same runtime families as CI, install the archive dependencies into an isolated virtual environment, and run the offline tests.

## Local PostgreSQL environments

Use the [separate development and testing databases](deploy/postgres/README.md) for local PostgreSQL work without connecting to production. The existing SQLite catalogs are unchanged.

See [database configuration and migrations](research/database/migrations.md) for connection settings, roles, backup prerequisites, and schema release procedures.

See [historical record sitemap generation](research/public/sitemaps.md) for bounded sitemap publication from crawlable historical records.

## Discover and collect public exports

For a durable catalog of discovered reset prefixes and their last observed ledger bounds, see [persistent reset discovery](research/persistent-reset-catalog.md).

For scheduled detection of newly listed or no-longer-listed historical ledger ranges, see [upstream historical coverage monitoring](research/upstream-coverage-monitoring.md).

The [Galexie storage format](https://developers.stellar.org/docs/data/indexers/build-your-own/galexie/data-lake-format) defines reset-specific paths and reverse-sequence object keys. The collector uses the fixed public S3 bucket, with no credentials or redirects.

```sh
python3 -m pip install -r requirements.txt
python3 tools/testnet/archive.py resets --all
python3 tools/testnet/archive.py list YYYY-MM-DD --limit 100
python3 tools/testnet/archive.py inventory > inventory.json
python3 tools/testnet/archive.py inventory YYYY-MM-DD
python3 tools/testnet/archive.py fetch YYYY-MM-DD 'PARTITION/BATCH.xdr.zst' --archive ./backups
python3 tools/testnet/archive.py audit ./backups
python3 tools/testnet/archive.py audit ./backups --verify-sequences
```

The `inventory` command exhausts all S3 listing pages for every discovered reset (or one explicitly selected reset), without fetching batch payloads. It reports each valid batch key, declared ledger range, compressed size, total batch count and bytes, merged ranges, unique ledger count, internal gaps, and any gap from ledger 2 to the first available ledger. Both `list` and `inventory` expose `key` (reset-relative, for existing collector commands), `source_key` (the exact complete S3 object key, including the reset prefix), `first` and `last` (inclusive bounds), `size_bytes` (listed compressed object size), `compression` (`zstd`), and `compression_suffix` (`.zst` or legacy `.zstd`). Compression is inferred from the recognized filename, not verified against the payload; unsupported object names are not ledger batches in these reports. Coverage is the unique ledger count divided by the number of ledgers from 2 through the last available ledger, not the entire reset lifetime. Empty listings have null bounds and coverage; the true terminal ledger and any trailing gap are unknown. The listing is a point-in-time observation, not an atomic snapshot or proof that objects can be downloaded or decoded. A failed page or repeated token/key aborts the inventory rather than returning a misleading partial report. `--limit` sets the S3 page size, not an overall cap. Save reports locally; they can be large.

Each reset inventory also reports `overlapping_batch_keys` (exact relative keys involved in any overlap), `overlapping_batch_count`, and `overlap_ranges` (disjoint inclusive intervals with a constant `batch_count` of at least two). `duplicate_ledger_count` counts distinct ledger sequences covered by multiple listed batches; `redundant_ledger_occurrences` counts extra claims beyond the first per ledger (a ledger covered three times contributes one duplicate ledger and two redundant occurrences). Adjacent nonoverlapping batches are not duplicates, and identical ledger numbers in different resets are never compared. Repeated listing identities still abort the scan. These are filename-range observations only: overlapping objects need not contain identical bytes or canonical ledger records. Physical object counts and compressed sizes remain unchanged.

The `resets --all` command follows every S3 continuation token and returns all valid reset-date prefixes in chronological order. It fails rather than printing a partial result if pagination fails or repeats a token or reset. This inventories prefixes currently exposed by the public bucket, not every reset in Testnet history or proof of complete ledger coverage within a prefix. Omit `--all` to inspect a single page. See the [dated reset inventory](research/galexie-reset-inventory.md) for the observed prefixes.

Use an actual reset date and exact relative key from the listing, including the partition if present. Continue paginated results with `--token` and the returned `next_token`. Fetch accepts both current and legacy compression suffixes, rejects invalid key ranges, validates available source headers, streams up to 1 GiB by default (adjust with `--max-bytes`), and never replaces an existing backup. Transient network failures and incomplete responses are retried from byte zero (three attempts by default; use `--attempts`). Collection requires a complete identity-encoded HTTP response with a valid Content-Length, verifies any supplied `--expected-sha256`, checks available S3 metadata, and saves ETag/version/last-modified headers as observations, not independent proof. It validates a complete single Zstandard frame and the first three XDR batch fields (start, end, element count), limits decoded output to 4 GiB by default (`--max-decoded-bytes`), and rejects trailing or truncated data. Individual LedgerCloseMeta records are not decoded. Backups are staged and synced before atomic publication under an exclusive local lock; failed attempts clean up staging. A process killed without cleanup can leave a hidden `.partial-*` directory and `.lock` directory: use the [abandoned staging recovery command](research/abandoned-staging-recovery.md) to inspect and safely remove eligible leftovers only after stopping all writers. Use an archive directory controlled by your account, not one writable by untrusted users. Pin both printed hashes separately. The audit checks each saved manifest and artifact, reports failures and merged declared ranges and internal gaps per reset, and exits nonzero when a verification fails. Neither batch-header validation nor a local audit establishes decoded individual ledger content or independently pinned consensus history. Use `audit --verify-sequences` to additionally decode every LedgerCloseMeta with the Python Stellar SDK, including older backups, require the embedded ledger sequences to match the manifest range in order, and reject extra or malformed XDR. Only passing batches contribute to the decoded audit coverage. Decompression reads fixed-size compressed chunks and limits the decoder window. Header-only collection does not write a decoded temporary file. Full verification and ingestion stream decoded bytes into a temporary file, checking `--max-decoded-bytes` (4 GiB by default) before each write; the standalone `tools/verify/ledger_records.py` uses the same path with a 128 MiB default. The temporary file is mapped read-only for XDR parsing and closed on success or failure, rather than retaining a complete decoded batch in Python memory. Individual ledger decoding and canonical encoding still require memory proportional to a ledger, and the limit is per active batch, not a global disk quota. Allow sufficient space in the system temporary directory for concurrent batches and any separately staged compressed files. This verifies sequence consistency, not ledger hashes or canonical consensus. Do not commit collected backups.

The browser also supports collection inspection, optional local export verification, and downloadable verification and collection reports. The collection view groups valid selected manifests by reset date, merges adjacent or overlapping declared ledger ranges, counts unique ledgers from ledger 2 through the highest recorded ledger, and displays missing leading and internal ranges. Reset summaries are included in the downloadable collection report. Invalid manifests do not contribute. The terminal ledger and trailing gap remain unknown, and absent ranges may exist in other backups. Select optional local exports to check each record’s SHA-256 against its manifest. The collection shows matched (unpinned), failed, or not-checked byte integrity separately from metadata format, independent pins, and consensus authenticity. Missing or duplicate filenames never count as verified. Independent pins can be checked in the single-backup verifier. Search results explicitly show that index contents have not been cryptographically checked. Collection coverage remains metadata-only, and the reports are local observations, not signed attestations.

### Resumable bulk downloads

```sh
python3 tools/bulk-download.py --reset YYYY-MM-DD --archive ./backups
python3 tools/bulk-download.py --all --archive ./backups
```

Run the same command again with the same archive directory to resume. Each reset's listing is fully paginated before collection, and its batches are processed in ascending ledger order. The `--all` option includes every currently listed reset, including the newest. Completed backup directories are the durable checkpoints: the downloader checks their exact reset/key location, listed compressed size, manifest and artifact digest, and decoded batch header before reusing them. Invalid or incomplete existing backups are reported as failures and never overwritten; inspect and repair them separately. A failed batch does not prevent other listed batches from being attempted. The JSON summary counts downloaded, reused, and failed batches by reset and includes per-key errors; any failure exits nonzero. A listing failure aborts the run, leaving already published backups available for the next invocation.

Resume is at whole-object boundaries, not HTTP byte offsets. Interrupted individual downloads restart at byte zero using the existing collector's retry policy. After a hard kill, follow the collector's stale lock and staging cleanup guidance above before retrying the affected object. The downloader is sequential, uses the existing per-object compressed and decoded limits (`--max-bytes` and `--max-decoded-bytes`), and never fetches a valid completed object's payload again. Reuse checks local consistency and current listed size, not same-size remote replacements or independent consensus authenticity. Keep independent pins and run the appropriate audit separately.

### Persistent storage paths

A collected object has one stable location relative to the chosen archive root:

```text
<reset-date>/<partition-if-present>/<batch-filename>.backup/
    <batch-filename>
    <batch-filename>.backref.json
```

Retain the exact source partition, filename, and compression suffix. A different reset has a separate directory even when its ledger numbers and object key are identical. Never reuse a published backup directory for a new download; the collector refuses existing destinations before requesting the object. The audit checks collected manifests against their reset directory, exact public source key, filename, and declared key range, and excludes misplaced or relabelled backups from coverage. Loose manually captured manifests from other sources remain supported by the byte audit.

This is a local append-only publication convention, not filesystem-enforced write-once storage or remote object locking. Keep the archive under your control and retain independent digest pins; moving, modifying, or deleting files outside the collector is still possible.

### Collection alerts

Run the alert command after each collection job on the host that owns the persistent archive. Preserve the collector's exit status even when it fails:

```sh
status=0
python3 tools/testnet/archive.py fetch YYYY-MM-DD 'PARTITION/BATCH.xdr.zst' --archive ./backups || status=$?
python3 tools/collection/alerts.py --archive ./backups --collection-exit-code "$status"
```

Replace the fetch example with the actual collection command and source key. The monitor writes a JSON report to stdout, one `ALERT:` line per finding to stderr, and exits nonzero if any alert is present. It reports collection errors, audit failures, empty or unavailable source listings, source gaps, uncollected published ranges, and gaps within locally retained reset history. A failed inventory does not suppress local audit failures. The archive is read-only during monitoring. By default all published resets are inspected; use `--reset YYYY-MM-DD` for one reset's coverage (local audit failures still cover the whole archive).

The daily Collection alerts workflow checks public source coverage without downloading exports or accessing the persistent archive. A failed run is visible in GitHub Actions and uses GitHub's configured workflow-failure notifications; enable those notifications for the responsible operator. For actual collection failures and local coverage, run the command on the persistent collection host and configure the job runner to notify on nonzero exit. No external notification credentials or persistent hosted storage are provisioned here.

Known historical gaps can repeatedly trigger alerts until addressed. The monitor does not infer missing ledgers beyond the last observed ledger, identify resets no longer present in either source or local storage, or claim consensus authenticity. A source coverage alert is not proof the data can never be recovered.

### Detect resets and keep collecting previous history

Run the reset watcher repeatedly (for example, from a system timer on a host with
persistent backup storage):

```sh
python3 tools/reset/collection.py --archive ./backups --max-batches 100 \
  --authorize-reset 2025-01-01
```

The first successful discovery starts tracking the newest public reset prefix.
Tracking and listing do not authorize collection. Supply `--authorize-reset` with
an exact reviewed reset date (the date above is illustrative); repeat it for each
approved reset on every invocation, including existing tracked resets. Without
these flags the watcher only observes listings. Newly discovered and previously
tracked but unapproved dates are reported in `awaiting_authorization`; neither
existing state nor a previous invocation grants permission. An explicitly approved
visible older prefix can also be enrolled. Keep the approved dates in operator-owned
scheduler configuration, and change it only after reviewing each reset.
Use the separate historical discovery/collection commands to backfill earlier
prefixes. Later polls detect every newly visible date after the newest tracked
date, keep prior reset inventories, and revisit their listings for late exports.
The watcher remembers observed keys even if they disappear from a later listing,
never regresses to an older date, and prioritizes earlier authorized tracked epochs for
downloads. It verifies existing backups against their manifests and observed
sizes instead of replacing them. New exports use the existing immutable,
reset-specific collector. The maximum number of download attempts per invocation
is bounded; remaining work is reported as pending. Run regularly enough to keep
up with incoming exports.

Keep the archive-local `.reset-collection.json` state alongside the backups
across invocations, including in recovery copies. A cooperating watcher lock
(`.reset-collection.lock`) prevents concurrent runs; remove a stale lock only
after verifying no watcher is running. A failed discovery leaves the last
state intact; listing and object failures are reported with a nonzero exit code
and retained work can be retried. Do not treat the report as proof of complete
pre-reset history: public prefix appearance may lag the actual network reset,
and previously unobserved or unavailable objects cannot be reconstructed by
the watcher. A missing prefix is reported separately, and the true terminal
ledger remains unknown.

## Validate representative historical exports

Run the live smoke check against the public data lake:

```sh
python3 tools/testnet/samples.py --archive ./backups
```

It enumerates reset prefixes, excludes the newest listed reset, and selects a small export from each of the oldest and most recent remaining resets. It checks at most ten listing pages per sampled reset, caps downloads at 64 MiB and decoded output at 256 MiB per object, and fails rather than silently substituting another reset. Use a fresh archive directory for each run. The JSON report records exact source keys, declared ledger ranges, byte sizes, observed headers, capture times, and both SHA-256 digests. The hashes are computed during the same run, not independently trusted pins. This is a reproducible smoke check, not exhaustive coverage or full XDR/consensus validation. The Historical samples CI workflow performs the same live check and preserves the report in its job log without committing downloaded exports.

## Reproducible research evidence

Use the offline [evidence package exporter](research/historical/evidence-packages.md) to preserve an exact compressed batch, its provenance manifest, and a reproducible verification report in a deterministic ZIP. Independently retain the package digest and verify the package before relying on it.

## Record and verify an export

Use Python 3.10 or newer. First obtain an export from a verified reset-specific source. Stellar's [public Galexie data lake](https://developers.stellar.org/docs/data/indexers/build-your-own/galexie/data-lake-format#the-public-stellar-data-lake) separates Testnet history by reset date.

```sh
python3 tools/testnet/backref.py capture batch.xdr.zst \
  --reset-date YYYY-MM-DD \
  --source-uri 's3://bucket/reset-date/partition/batch.xdr.zst' \
  --first-ledger 2 --last-ledger 63 --out batch.backref.json
```

Replace the example values with the actual reset, object key, and ledger range. Save the two printed SHA-256 values independently of the artifact and manifest.

```sh
python3 tools/testnet/backref.py verify batch.xdr.zst \
  --manifest batch.backref.json \
  --expected-sha256 '<independent artifact digest>' \
  --expected-manifest-sha256 '<independent manifest digest>'
```

The manifest digest binds its exact serialized bytes, including provenance metadata. The artifact digest binds the export's bytes. Verification without an independent pin checks internal consistency only. Even with both pins, the tool does not validate decoded XDR, ledger coverage, source authenticity, or consensus history. Keep sensitive data and credentials out of this public repository.

## Development

```sh
python3 -m pip install -r requirements.txt
python3 -m unittest discover -s tests -t . -v
node --test tests/*.test.mjs tests/*/*.test.mjs
```

See the [provenance specification](research/issue-33-testnet-backup-backref.md) and [tracking issue](https://github.com/JFWooten4/agenda/issues/33) for the remaining historical verification work.
