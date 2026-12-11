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

The version-2 snapshot additionally records `observed_at_utc`, the UTC time
at completion of the full scan, and `observations`, a mapping from reset date
to exact relative object key to `first_observed_at_utc` and
`last_observed_at_utc`. The first recorded time is preserved across subsequent
scans, including size changes and reappearance; the last time advances only
when the object is listed again. Missing keys and reset prefixes retain their
history without being included in the currently visible inventory. A version-1
baseline can still be read: timestamps for objects not yet seen by a
timestamped scan are null, and the first subsequent sighting establishes both
timestamps. No earlier times are inferred. A failed scan or a clock moving
backward does not produce a replacement snapshot.

The comparison is against the previous successful observation, not a trusted
publication timestamp. A previously absent object that reappears is new to that
comparison. Same-size replacements can be flagged when listed metadata changes.
Existing version-1 and version-2 snapshots remain valid: metadata absent from either
observation is unknown, not a confirmed change, and the next successful
snapshot establishes the available baseline. ETags are opaque (not necessarily
MD5 hashes); unchanged listing fields do not establish unchanged bytes.
Missing or changed objects are observations for investigation, not instructions
to remove or overwrite archived bytes. Listings are not atomic or independent
proof of content or consensus.

The scheduled [upstream coverage monitor](upstream-coverage-monitoring.md)
compares each complete inventory with the last successful workflow artifact,
summarizes reset-qualified ledger-range additions and removals, and opens or
updates a GitHub issue when coverage changes. Its first scan establishes a
baseline without reporting every existing batch as new. The local systemd
inventory timer also compares against its previous on-disk snapshot. Durable
downstream queueing and storage remain separate collector responsibilities.

The existing Archive integrity workflow automatically executes the offline
discovery regression tests through unittest discovery.
