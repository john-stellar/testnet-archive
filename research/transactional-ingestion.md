# Transactional ledger ingestion

Initialize a dedicated PostgreSQL database using an operator-controlled libpq
connection configuration (PGHOST, PGDATABASE, PGUSER, and secure authentication).
Install the archive dependencies and psycopg, then run:

```sh
python -m pip install -r requirements.txt 'psycopg[binary]==3.3.2'
python tools/ledger_ingestion.py --initialize
python tools/ledger_ingestion.py --artifact /archive/path/FFFFFFFD--2-3.xdr.zst --manifest /archive/path/manifest.json
```

One reset-qualified Galexie batch is one database transaction. A bounded
private copy of the compressed bytes and manifest is checked for digest,
size, source identity, XDR structure, and exact contiguous ledger sequences.
The transaction inserts the immutable batch identity and its raw ledger
close metadata and its unsigned 32-bit protocol version, taken directly from
`LedgerHeader.ledgerVersion`, not the `LedgerCloseMeta` union discriminant or
the network's current version. The reset and sequence form the ledger primary
key. Ordered transaction and operation projections carry that same version.
Re-run `--initialize` on existing ingestion databases to backfill versions
from their canonical XDR in one transaction; no historical version is guessed.
The separate normalized schema already retains `ledger_version` on its
reset-qualified ledger header; its population remains separate integration work.
A repeated or overlapping batch must agree with existing bytes; conflicting
metadata or records abort instead of overwriting data. A late decoding error,
constraint violation, or failed commit cannot acknowledge partial ingestion.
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

## Incremental raw archive statistics

Re-run initialization when upgrading a database, then read the committed
reset-qualified totals without scanning source rows:

```sh
python tools/ledger_ingestion.py --initialize
python tools/ledger_ingestion.py --statistics
```

The statistics table contains one row per ingested reset. A batch contributes
its compressed artifact size once per distinct source key; overlapping batch
objects still count separately. A ledger contributes its raw close-meta byte
length, transaction processing count (including failures), and submitted
operation count (including fee-bump inner operations) once per distinct
reset and sequence. These are raw archive counts, not effective changes,
normalized explorer rows, event coverage, or physical PostgreSQL disk usage.
No homepage publication is implied. An empty initialized archive returns an
empty list; an uninitialized database fails rather than reporting zero.

The writer accumulates only successful new inserts and applies one additive
upsert per batch in the same transaction; duplicate retries do not update the
totals. PostgreSQL serializes concurrent increments on the reset row, and
any late failure rolls back source rows and statistics together. Initialization
creates and backfills the statistics table once under exclusive source-table
locks; subsequent initialization does not rescan the ledger XDR for statistics.
The backfill validates stored canonical records and projected protocol versions.
The table is maintained by the ingestion command, not arbitrary manual SQL
writes. If an operator repairs or deletes source rows directly, stop writers,
drop the statistics table, and re-run initialization before serving statistics.
