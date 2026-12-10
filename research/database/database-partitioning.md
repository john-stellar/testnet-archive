# Evaluate reset and ledger-range partitioning

Decision for checklist-0149: retain the current indexed PostgreSQL tables until
representative archive measurements justify a migration. Evaluate declarative
partitioning by reset first; add ledger-range subpartitions only for sufficiently
large resets with frequent bounded-ledger queries. Do not partition on ledger
sequence alone: Testnet resets reuse sequences.

## Alternatives

| Layout | Reset-qualified point/range | Hash lookup without reset or ledger | Operational cost |
| --- | --- | --- | --- |
| Existing heap with B-tree indexes | One table, selective index available | One table, hash index available | Lowest |
| LIST by reset date | Prunes other resets | Searches each reset | Provision a partition per reset |
| LIST by reset date, then RANGE by ledger sequence | Prunes both dimensions when supplied | Searches every leaf | Provision ranges and maintain many indexes |

Reset-only partitioning isolates backfills, vacuum, and maintenance by reset.
Range subpartitioning adds smaller indexes and finer-grained maintenance but
increases planning and catalog overhead. Neither removes the need for the
existing hash, account, asset, and contract history indexes. A hash or identity
lookup lacking partition keys cannot benefit from equivalent pruning. Prefer
explicit reset and ledger predicates when known; never invent them to optimize
a query.

## Schema compatibility

- The transaction envelope/result keys in migration 0010 contain both reset
  date and ledger sequence. Their primary keys, ledger-scoped hash uniqueness,
  and composite foreign key are compatible with both layouts. Derived account,
  asset, contract, and ledger-entry-change positional keys have a similar shape;
  validate their constraints, generated columns, and query plans individually.
- The ledger header's unique (reset_date, ledger_hash) constraint in migration
  0009 is compatible with reset-only partitioning but not ledger-range
  subpartitioning. Adding ledger_sequence to the unique key would weaken its
  existing semantics. Keep it reset-only or unpartitioned unless a separate,
  transactionally maintained uniqueness registry is designed and validated.
- Contract events in migration 0013 have a globally unique identity id and
  topics reference that id. Partitioning by reset would require a coordinated
  identity and foreign-key redesign or a separate identity registry. Do not
  silently weaken the global primary key. Assess the other small catalogs,
  import jobs, and audit tables separately; they need not share this layout.
- PostgreSQL requires unique and primary keys on partitioned tables to include
  the partition keys, including descendant partition keys. It uses local leaf
  indexes rather than one global index. See the
  [PostgreSQL 16 partitioning documentation](https://www.postgresql.org/docs/16/ddl-partitioning.html).

## Reproducible evaluation

Use a disposable PostgreSQL 16 database, never a production DSN. Install the
existing requirements-postgres.txt dependencies and run:

```sh
python -m unittest discover -s tests -t . -p test_database_migrations_partitioning.py -v
```

Set ARCHIVE_TEST_MIGRATION_DSN to the disposable database using the existing
test-service configuration. The database-migrations CI workflow already
discovers this test. It builds three independent temporary-use schemas from
the real transaction-envelope/result migration, keeping all indexes and
constraints; the two partitioned variants differ only in the physical layout.
The test inserts 8,000 envelopes and matching results per layout: two
synthetic resets, 2,000 ledgers each, two transactions per ledger, identical
hashes across resets, and fixed-size synthetic payloads (not valid Stellar
XDR). Each nested reset has two adjacent half-open ledger ranges.

The expected and asserted number of scanned envelope relations is:

| Query | Heap | Reset | Reset + range |
| --- | ---: | ---: | ---: |
| Reset and exact ledger | 1 | 1 | 1 |
| Reset and bounded ledger range | 1 | 1 | 1 |
| Reset and range crossing a partition boundary | 1 | 1 | 2 |
| Reset and transaction hash | 1 | 1 | 2 |
| Transaction hash across resets | 1 | 2 | 4 |

The test also verifies identical ordered query results, cross-reset hash
matches, parent-to-child joins, duplicate rejection, foreign-key enforcement,
and failure on missing partition bounds. It prints JSON observations for
transactional load time, total leaf bytes (heap, TOAST, and indexes),
EXPLAIN ANALYZE planning/execution times, and shared buffer hits/reads.
These are measurements of a small synthetic workload, not production speed
predictions. CI asserts correctness and pruning, not machine-dependent
timings. No measurements are claimed before the test actually runs.

## Adoption gate

Before changing a live schema, repeat on a separately restored representative
archive with its real reset distribution, event density, payload size, and
query concurrency. Measure baseline and both candidates using multiple
repetitions, cold/warm cache separately, bounded range and cross-reset hash
and activity searches, concurrent verified ingestion, WAL volume, storage,
vacuum, planning overhead, p95 latency, and recovery/restore time. Record
hardware, PostgreSQL version, memory, partition count, and workload sizes.
Select range widths by observed bytes and query selectivity, not by the
synthetic 1,000-ledger range. Adopt only if the improvement meets an
operator-approved latency/throughput target without unacceptable regressions
in broad searches or ingestion, and the maintenance and recovery plan passes.

Provision reset partitions and upcoming ranges before importing. Use
half-open ranges and a final upper bound of 4294967296 when covering the
maximum uint32 ledger. Fail closed on missing bounds rather than silently
routing records to a catch-all; serialize provisioning and validate existing
bounds. Keep related parent/child tables aligned. A regular PostgreSQL table
cannot be converted in place to a partitioned table. A future forward
migration must build shadow tables, validate exact row counts, XDR bytes,
constraints and references, reconcile concurrent writes or quiesce ingestion,
and atomically switch readers/writers. Rehearse backups, restore, rollback,
and locking. Never drop historical partitions as routine retention; detaching
requires an explicit verified archival and recovery plan.

This evaluation does not modify existing migrations, partition production
tables, alter retention, or assert a production performance improvement.
