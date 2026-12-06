# Database and storage reconciliation

Run against the existing import-job SQLite database and the dedicated archive
directory used by the worker, preferably with collectors and other storage
writers stopped:

```sh
python3 tools/reconcile-archive.py --database /path/to/jobs.sqlite --archive /path/to/archive
```

The read-only command takes one database snapshot and enumerates the complete
storage listing. Only the checkpointed prefix of each job is expected to be
present. Repeated jobs are deduplicated by the exact reset-qualified archive
key; differing recorded compressed sizes for the same key are conflicts.
It checks the artifact's listed size and the presence and bounded size of its
paired provenance manifest. Untracked objects may come from manual collection
or a publication interrupted before its database checkpoint. They are reported
for investigation, never deleted or automatically adopted. An upstream
discovery observation is not proof that an object was imported.

Exit 0 means no discrepancies were found, 1 means discrepancies or untracked
objects were found, and 2 means a complete reconciliation could not be
performed. A failed database read or interrupted listing cannot produce a
clean report. The database and listing are not a distributed atomic snapshot;
repeat under quiescent writers before acting on discrepancies.

The reconciliation function accepts the existing provider-independent storage
interface, including a configured S3 adapter; the CLI uses local storage.
The current database is the worker's SQLite checkpoint catalog, not a future
PostgreSQL object catalog. The report is a presence and size check, not a
manifest-content, SHA-256, or consensus verification. Use the independent
archive-pin audit for byte verification. The existing Python CI matrix
discovers the offline reconciliation tests.
