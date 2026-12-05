# Incremental public batch discovery

Use the existing credential-free Galexie inventory from a periodic collector.
The discovery command exhausts all reset and object listing pages, including
older resets, and compares exact reset-date and relative-key pairs. It does not
download or verify objects, nor does it assume a monotonically increasing ledger
sequence across resets.

First run (all currently visible batches are candidates, not necessarily recent
publications):

```sh
python3 tools/discover-batches.py > discovery.next.json &&
  mv discovery.next.json discovery.json
```

Subsequent runs, with the previous successful report retained:

```sh
python3 tools/discover-batches.py --previous discovery.json > discovery.next.json &&
  mv discovery.next.json discovery.json
```

Use one writer and keep these local reports out of version control. In a
collector, persist or process the candidate queue successfully before advancing
the baseline; otherwise a failed downstream download could be skipped on the
next scan. The prior report is unchanged on a listing failure. The report
contains the next complete snapshot plus `new_batches`, `missing_batches`, and
`changed_batches` (same reset and key with a changed listed size or metadata).
Each candidate carries the reset date, exact relative key, declared inclusive
ledger range, listed compressed size, and available S3 ETag, LastModified, and
StorageClass observations (`etag`, `last_modified`, and `storage_class`).
Changes include both observations and the exact `changed_fields`. Use the
existing fetch command for each accepted candidate.

The comparison is against the previous successful observation, not a trusted
publication timestamp. A previously absent object that reappears is new to that
comparison. Same-size replacements can be flagged when listed metadata changes.
Older schema-version-1 snapshots remain valid: metadata absent from either
observation is unknown, not a confirmed change, and the next successful
snapshot establishes the available baseline. ETags are opaque (not necessarily
MD5 hashes); unchanged listing fields do not establish unchanged bytes.
Missing or changed objects are observations for investigation, not instructions
to remove or overwrite archived bytes. Listings are not atomic or independent
proof of content or consensus. Scheduling, durable queueing, and storage are
separate collector responsibilities.

The existing Archive integrity workflow automatically executes the offline
discovery regression tests through unittest discovery.
