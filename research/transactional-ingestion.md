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
Historical imports buffer at most 128 ledger rows or 8 MiB of XDR per chunk
(except an individually larger ledger, still subject to the decoded artifact
limit). Each chunk uses one set-based PostgreSQL INSERT and one ordered
locking read to verify all stored XDR bytes and protocol versions, including
rows already present. Chunk boundaries are not commit boundaries.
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
