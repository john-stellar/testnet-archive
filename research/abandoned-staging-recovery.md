# Abandoned staging and multipart recovery

Use an operator-controlled storage root. Stop **all** writers sharing the
selected namespace before applying cleanup, including manual collectors,
scheduled timers, import workers, replication, database backups, and other
hosts or processes using the same storage. Wait for outstanding uploads to
finish. Age alone is not evidence that an upload or file is abandoned.
Do not run this maintenance against shared namespaces with uncoordinated
writers. Review dry-run output first; retain any evidence needed for recovery.

```sh
python tools/cleanup_abandoned.py archive --root /srv/archive
python tools/cleanup_abandoned.py archive --root /srv/archive --apply --writers-stopped
python tools/cleanup_abandoned.py objects --root /srv/object-store
python tools/cleanup_abandoned.py database --root /srv/database-backups
python tools/cleanup_abandoned.py s3 --bucket archive-production \
  --prefix testnet/ --expected-owner 123456789012 --region us-east-1
```

The default is read-only with a 24-hour minimum age; use `--age-hours`
to change it (1–8760). Apply requires both `--apply` and
`--writers-stopped` in every mode. Archive and database apply also acquire
their existing maintenance locks without waiting; direct writers must
still be stopped. The root must be a trusted existing directory.

Archive cleanup recognizes valid reset-qualified collector staging
directories and empty per-batch reservation directories. Unknown children,
symlinks, hard-linked files, and newer files prevent stage deletion;
remaining stages prevent reservation deletion. Published backups and
quarantined objects are never traversed. Database cleanup only recognizes
root-level incomplete dump directories and known children. Local object
cleanup only recognizes reserved staging filenames; hard-linked stages
are intentionally retained for manual inspection. Unknown files are not
deleted. Run with the appropriate mode for each distinct root.

S3 cleanup uses the AWS endpoint, an explicit slash-terminated prefix, and
the expected AWS account ID. Use an administrative identity scoped to the
dedicated bucket and namespace, with permission to list multipart uploads
and abort multipart uploads; no object deletion permission is necessary.
Every listing page is read before aborting any upload. Only exact old
upload IDs are aborted, never published objects or versions. The initiation
timestamp does not indicate recent part activity, so the writer-stop
requirement is essential. Apply the same flags as in the local example.
Provider errors are failures; review and rerun after resolving them.
An interrupted cleanup may have removed some eligible stages or uploads;
rerun under the same maintenance conditions. No live storage is modified
by the offline tests.
