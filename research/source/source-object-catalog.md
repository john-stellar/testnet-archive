# Persistent source object discovery

Run a complete anonymous Galexie inventory and record the observations in a
persistent SQLite database on the collection host (Python standard library,
no additional dependencies):

```sh
python3 tools/persist-source-objects.py /path/to/persistent/source-objects.sqlite3
```

Repeat the same command with the same database path. Keep the database outside
the repository and on storage that survives restarts. The command uses the
existing all-reset, paginated inventory implementation; it does not download
or decode ledger exports. The separate JSON incremental-discovery command
remains available for existing consumers.

Each object is identified by source, reset date, and exact full object key;
the original relative key, inclusive ledger range, listed compressed size,
and Zstandard compression family are retained. Both .zst and .zstd suffixes
remain in the original key. First and last successful observation IDs and
UTC timestamps are available via the source_object_status view.

For example, inspect the current observations using SQLite:

```sql
SELECT reset_date, relative_key, first_ledger, last_ledger, size_bytes,
       first_seen_at, last_seen_at, listed_in_latest_scan
FROM source_object_status
ORDER BY reset_date, first_ledger, relative_key;
```

A repeated discovery updates the existing record rather than duplicating it;
a changed listed size updates the last observed size. Objects absent from the
latest complete scan remain in the database with listed_in_latest_scan = 0.
They are not removed, and reappearance preserves first-seen identity. A scan
and its records commit together; a listing or database failure cannot advance
the successful scan baseline. A writer reservation serializes concurrent
refreshes, with a 60-second lock acquisition timeout.

Listing observations are not guarantees of present availability, immutable
content, imported coverage, or consensus authenticity. Same-size replacements
cannot be detected by these records. This is a durable discovery catalog, not
the future hosted PostgreSQL ledger database or an import queue. Back up the
database with SQLite's backup facilities; do not copy a live database without
coordinating with writers. The existing Python CI matrix exercises persistence,
deduplication, reset separation, paginated discovery, and transaction rollback.
