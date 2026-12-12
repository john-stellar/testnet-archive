# Transactional ledger ingestion

Initialize a dedicated PostgreSQL database using an operator-controlled libpq
connection configuration (PGHOST, PGDATABASE, PGUSER, and secure authentication).
Install the archive dependencies and psycopg, then run:

```sh
python -m pip install -r requirements.txt 'psycopg[binary]==3.3.2'
python tools/ledger/ingestion.py --initialize
python tools/ledger/ingestion.py --artifact /archive/path/FFFFFFFD--2-3.xdr.zst --manifest /archive/path/manifest.json
```

One reset-qualified Galexie batch is one database transaction. A bounded
private copy of the compressed bytes and manifest is checked for digest,
size, source identity, XDR structure, and exact contiguous ledger sequences.
Each decoded header must also match its recorded SHA-256 hash before its
ledger row can be stored. A mismatch rolls back the entire batch, including
any earlier ledger rows. This is an internal consistency check, not an
independent checkpoint or consensus proof.
The transaction inserts the immutable batch identity and its raw ledger
close metadata and its unsigned 32-bit protocol version, taken directly from
`LedgerHeader.ledgerVersion`, not the `LedgerCloseMeta` union discriminant or
the network's current version. The reset and sequence form the ledger primary
key. Ordered transaction and operation projections carry that same version.
Re-run `--initialize` on existing ingestion databases to backfill versions
from their canonical XDR in one transaction; no historical version is guessed.
The separate normalized schema retains `ledger_version` on its
reset-qualified ledger header; publish it using the explicit step below.
A repeated or overlapping batch must agree with existing bytes; conflicting
metadata or records abort instead of overwriting data. A late decoding error,
constraint violation, or failed commit cannot acknowledge partial ingestion.
Historical imports buffer at most 128 ledger rows or 8 MiB of XDR per chunk
(except an individually larger ledger, still subject to the decoded artifact
limit). Each chunk uses one set-based PostgreSQL INSERT and one ordered
locking read to verify stored XDR bytes, protocol versions, and all three
projected counts, including rows already present. Chunk boundaries are not
commit boundaries.
Readers see committed rows only. Retry the entire batch on a transient
database failure; the connection must be idle so ingestion cannot succeed
inside an uncommitted outer transaction.

The SQL tables are a minimal ingestion foundation, not a normalized explorer
schema or a migration system. The existing collection worker and source
discovery catalog are unchanged. This command ingests locally retained bytes;
object storage publication cannot join a PostgreSQL transaction. It does
not assert consensus authenticity or independent digest pinning. The
PostgreSQL CI service exercises real commits, rollback, overlap, and retries
using synthetic XDR in an isolated database.

## Publish committed batch coverage

Use the same database connection configuration to export the public coverage
snapshot from completed ingestion transactions:

```sh
python tools/publish/coverage.py --committed-database
```

This read-only snapshot uses the reset-qualified `ingested_batches` ranges,
which are committed atomically with their decoded ledger records. A separate
reader cannot see a partially inserted batch, and the publisher rejects
connections already in a transaction to avoid exposing their uncommitted
writes. Failed transactions leave the previously published coverage unchanged.
Adjacent and overlapping committed ranges are merged per reset; gaps remain
uncovered. The JSON shape is the same as the existing file-audit mode, which
continues to report verified local artifacts rather than database imports.
Use the committed-database mode for imported coverage; it does not publish
normalized explorer records or claim independent consensus verification.
The command emits a snapshot to stdout only after its read transaction succeeds;
deploy it using the existing snapshot hosting mechanism.

## Imported archive statistics

Each newly ingested ledger stores its transaction, submitted operation, and
committed event counts in the same row and transaction as its original XDR.
The counts use the existing ordered projections: fee-bump operations come
from the inner envelope, failed transaction submissions remain represented,
and system and contract events are counted at their original positions,
excluding diagnostic observations. Repeat or overlapping imports cannot add
a second count for the same reset and ledger sequence. Separate resets count
independently. A rollback leaves the previous totals unchanged. Re-run
`--initialize` to backfill existing rows from canonical retained XDR; an
invalid or incomplete projection aborts initialization instead of guessing.

Run `python tools/ledger/ingestion.py --summary` against the initialized
PostgreSQL database to obtain the public `stellar-testnet-import-totals-v1`
JSON snapshot. A single SQL statement reads all four counts and its UTC
observation timestamp consistently from the maintained per-reset statistics,
without scanning the ledger table or decoding the archive again.
An initialized empty archive returns actual zero counts. The command does
not update the static web deployment; the host must atomically publish its
successful output as `archive-summary.json` after ingestion. Never replace a
previous snapshot if the export fails.

## Incremental per-reset archive statistics

Re-run initialization when upgrading a database, then read the committed
reset-qualified totals without scanning source rows:

```sh
python tools/ledger/ingestion.py --initialize
python tools/ledger/ingestion.py --statistics
```

The statistics table contains one row per ingested reset. A batch contributes
its compressed artifact size once per distinct source key; overlapping batch
objects still count separately. A ledger contributes its retained close-meta
byte length and projected transaction, operation, and committed event counts
once per distinct reset and sequence. Byte totals are logical artifact and
XDR sizes, not physical PostgreSQL disk usage. The public summary sums only
the maintained reset rows, preserving its existing JSON contract.

The writer accumulates only successful new inserts returned by each bulk
INSERT and applies one additive
upsert per batch in the same transaction; duplicate retries do not update the
totals. PostgreSQL serializes concurrent increments on the reset row, and
any late failure rolls back source rows and statistics together. Initialization
creates and backfills the statistics table once under exclusive source-table
locks, after any required per-ledger count backfill. Subsequent initialization
does not rescan source rows for statistics. The table is maintained by the
ingestion command, not arbitrary manual SQL writes. Do not repair or delete original source rows directly. For incorrect derived
fields or totals, use the explicit maintenance operation below.

## Correct derived database records

After following the [administrator conflict-resolution procedure](administrator/conflict-resolution.md),
stop ingestion and publication writers, retain the original artifact and manifest
bytes and independent pins, and take a verified private database backup.
On the initialized ingestion database, use the operator's libpq configuration:

```sh
python tools/ledger/ingestion.py --rebuild-derived
```

This maintenance operation recomputes protocol versions, transaction counts,
operation counts, and committed event counts from the exact stored close-meta
XDR, then rebuilds the per-reset aggregate statistics. It validates canonical
XDR, the recorded header hash, and the reset-qualified row's ledger sequence
before changing derived values. These are internal checks, not independent
consensus or artifact verification. The operation cannot correct corrupt or
conflicting original evidence; use verified recovery instead.

The transaction locks the source and statistics tables against concurrent
writers, streams one ledger at a time, and updates only differing derived
fields. It neither modifies the source batch identities, raw close-meta bytes,
artifacts, manifests, nor quarantine evidence, nor creates new coverage.
A late failure rolls back all corrections and aggregate changes. Repeated
execution against the same valid evidence produces the same derived values;
the JSON receipt reports checked and corrected ledger counts only after commit.
Retain the pre-correction backup, decoder version, and receipt with the private
incident record. Validate totals, source identities, and publication before
resuming writers. Allow maintenance time, transaction storage, and WAL space
for a full archive scan. This is not a rebuild of every normalized SQL table.

## Derived representation version

The standalone ingestion database records its materialized ledger projections
and aggregate statistics in `ingested_projection_version`, independently of
the original compressed artifacts, manifests, close-meta XDR, network protocol
versions, and numbered SQL migrations. The current representation version
is defined by `PROJECTION_VERSION` in the ingestion writer. Bump it when a
decoder or projection change alters the materialized representation or its
semantics; a dependency upgrade alone need not change it.

Run `--initialize` on upgrade, then inspect the versions:

```sh
python tools/ledger/ingestion.py --projection-version
```

A fresh empty database starts at the supported version. A nonempty legacy
database without a version marker starts at 0 (unknown). An ordinary import
requires an exact version match; a mismatch does not quarantine valid source
evidence. Use the maintenance procedure above to rebuild and advance the
marker atomically with all derived changes. A failed rebuild leaves the old
version and projections committed; older software cannot downgrade a newer
representation. Readers continue to see the last committed representation
during the rebuild. This is a version for the active materialization, not a
store of parallel historical projections or a version for the separate
normalized SQL schema. Retain the decoder software version and backup for
reproducibility.

## Quarantine rejected historical records

The ingestion command preserves a complete, bounded staged batch and its
original manifest beside the input artifact in `.ledger-quarantine/` when
manifest/identity validation, ledger decoding, header verification, or an
immutable database identity check rejects the records. Each evidence directory
is keyed by the SHA-256 of its rejection metadata and holds `artifact.bin`,
`manifest.bin`, and `rejection.json` (classification, original artifact name,
sizes, and SHA-256 digests). Repeated identical evidence is verified rather
than replaced. The original error still fails ingestion; the database transaction
is rolled back before quarantine, so neither coverage nor statistics advance.

The artifact's parent must be writable by the ingestion operator. Keep the
quarantine private and review its contents before any manual recovery; no
rejected files are automatically promoted or named as canonical backups.
Missing files, interrupted staging, configured decoding-limit exhaustion,
database/SQL failures, and errors in optional external evidence configuration
are not recorded as rejected historical records. Quarantine storage failures
also fail ingestion. The existing separate upstream object-conflict quarantine
continues to retain conflicting collector responses.

Follow the [administrator conflict-resolution procedure](administrator/conflict-resolution.md) before retrying a disputed import or recovering committed history.

## Incremental account and contract activity

For a database that hosts the normalized activity tables, apply the numbered
PostgreSQL migrations and run `--initialize` before enabling activity indexing.
Pass `--index-activity` when importing a batch to publish classic account, exact
muxed-account, and contract ledger/transaction references in the same transaction
as its source records. Standalone ingestion without the normalized schema remains
supported without this option.

Existing unindexed ledgers can be processed without reimporting their artifacts:

```sh
python tools/ledger/ingestion.py --update-activity
```

Each invocation commits at most 128 pending ledger identities, or reports zero
when caught up. Run repeatedly after imports that did not enable indexing.
The per-ledger marker and partial pending index do not depend on a maximum
sequence: earlier gap fills and distinct resets remain independently eligible.
Only pending ledgers are decoded, including empty ledgers, and each completion
marker commits with all its references. Identical overlapping imports skip
completed ledgers; parent references precede transaction references, and existing
normalized rows are never replaced. A failed write rolls back the entire batch
or catch-up chunk. This is additive reference publication, not a correction of
existing index records, a balance snapshot, or proof of successful invocation.


## Publish and accept public ledger records

For the database serving the public search and HTML record routes, apply the
numbered PostgreSQL migrations and initialize ingestion before importing.
After each committed import (including older imports), run:

```sh
python tools/ledger/ingestion.py --publish-headers
```

Each invocation publishes at most 128 missing reset-qualified headers from
retained canonical close metadata, in one transaction. Repeat until
`headers_published` is zero. A failed chunk commits no headers. The step
preserves the original XDR and already published identities; it is not a
repair or verification scan of previously published headers. Standalone raw
ingestion remains supported without the normalized schema, but raw rows
alone do not appear in the public ledger search or record pages.

Configure the public read-only service's search and archive database
connections to read the published header table. As a production acceptance
check, select a known imported reset, ledger sequence, and expected ledger
hash from the retained verified header, then use the actual public service
origin (not necessarily the static explorer) in a fresh anonymous session:

- Request `/api/v1/search/ledgers?q=SEQUENCE&reset=RESET`; require HTTP 200,
  an exact reset-qualified match, and the expected hash.
- Open `/records`, follow the ledger list, filter by the reset using
  `/records/ledgers?reset=RESET`, and follow pagination until the known
  ledger's detail link is visible.
- Open `/records/ledgers/RESET/SEQUENCE` and require HTTP 200, the expected
  reset and sequence, and the same ledger hash. Do not count an empty list,
  login challenge, redirect, 404, or 503 as successful acceptance.
- Retain the public origin, UTC check time, reset, sequence, expected hash,
  and observed results with the release acceptance record. Repeat for
  representative imported resets and after recovery or backfills.

The PostgreSQL ledger ingestion CI exercises real compressed fixture imports,
bounded publication, rollback, overlapping retries, anonymous HTTP search,
reset-filtered browse links, and exact detail hashes. It does not establish
that a particular deployed production origin has been populated or that
consensus authenticity has been independently verified.

## Second historical reset acceptance

The PostgreSQL ledger-ingestion CI imports and publishes one reset before
adding a second reset with a different valid ledger header at the same
sequence and the same reset-relative Galexie object key. It verifies
reset-qualified public search and record-page responses before and after
the second publication, absence of a first-reset-only ledger in the second
reset, committed coverage per reset, unchanged first-reset source rows and
retained bytes, and retry idempotency.

This is a disposable PostgreSQL exercise with synthetic XDR, not evidence
that a second live historical reset has been imported into production.
For production acceptance, repeat the checks with independently retained
and verified batches in the authorized deployment, recording both reset
identities, exact source keys and digests, published coverage, and scoped
record lookups. Do not replace first-reset artifacts or treat a missing
second-reset record as a global absence claim.
