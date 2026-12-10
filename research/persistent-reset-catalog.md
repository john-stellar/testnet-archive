# Persistent reset discovery catalog

The reset catalog stores public Galexie listing observations separately from
local backups and imported ledger records. It uses Python's built-in SQLite
support; no credentials, hosted database, or additional dependencies are needed.

```sh
mkdir -p backups
python3 tools/reset/reset_database.py --database backups/resets.sqlite3
python3 tools/reset/reset_database.py --database backups/resets.sqlite3 --list
```

A refresh exhausts every reset and object listing page using the existing
inventory service. It creates one row per source and reset date, including
prefixes with no batch objects. Subsequent refreshes preserve the first-seen
timestamp, update the last-seen timestamp and listed batch count, compressed
size, and available ledger bounds, and mark missing prefixes as not currently
visible without deleting their last known observations. Last-checked timestamps
refer to the completed inventory, not the actual network reset time. A failed
listing or database write rolls back the entire refresh. Concurrent writers are
serialized by SQLite; a writer unable to acquire the lock within 30 seconds
fails rather than overwriting another observation. The read-only command works
without contacting the upstream source.

These rows establish neither imported history, download availability, complete
coverage, nor consensus authenticity. An empty visible prefix has null ledger
bounds; a disappeared prefix retains its previous bounds. Keep the database
outside the public web directory and do not commit it. This catalog is a
standalone discovery-stage database, not the eventual hosted PostgreSQL
database for decoded ledger history.
