# PostgreSQL reset and source inventory schema

Migration 0002 adds the hosted equivalents of the SQLite discovery catalogs.
Apply it using [the migration runner](../database/database-migrations.md). Existing
SQLite files, collection commands, and the source inventory API are unchanged;
this migration does not copy or invent source observations.

- `source_scans`: one completed all-reset listing per source. The generated
  bigint ID is the ordering key within a source; timestamps use `TIMESTAMPTZ`.
- `discovered_resets`: source-qualified reset dates, first/last scan IDs,
  last observed batch count, compressed bytes, and inclusive listed bounds.
  Empty observed prefixes have zero counts and null bounds.
- `source_objects`: exact source/reset/full key and reset-relative key,
  inclusive unsigned-32-bit ledger bounds (stored as bigint), compressed byte
  count, Zstandard compression family, and first/last scan IDs. Foreign keys
  prevent cross-source scan references and orphaned reset identities.
- `source_reset_status` and `source_object_status`: observation timestamps
  and visibility relative to the latest completed scan for that source.
  Disappeared records retain their last-known metadata. An empty prefix can
  be visible without having any objects.

The future writer must serialize scans for each source, validate canonical
Galexie object keys and ledger bounds using the existing discovery parser,
and insert a scan, reset summaries, and object upserts in a single transaction
after complete pagination. It must preserve first-seen IDs, advance last-seen
IDs only for observed records, and never delete a record just because a scan
omits it. Reset summary counts and byte totals are the last successful
observations; the writer must compute them from that scan, not the retained
object history. The schema does not enforce aggregate consistency or scanner
chronology by itself. The latest scan ID is authoritative for visibility, not
wall-clock ordering.

These are listing observations, not proof of payload integrity, consensus,
continuous coverage, or imported history. No production database is accessed
by the migration tests. The PostgreSQL CI service exercises the real migration
and relational constraints.
