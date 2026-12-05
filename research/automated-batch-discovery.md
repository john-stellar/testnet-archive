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
`changed_batches` (same key with different listed size). Each candidate carries
the reset date, exact relative key, declared inclusive ledger range, and listed
compressed size. Use the existing fetch command for each accepted candidate.

The comparison is against the previous successful observation, not a trusted
publication timestamp. A previously absent object that reappears is new to that
comparison, and same-size replacements cannot be detected by this listing.
Missing or changed objects are observations for investigation, not instructions
to remove or overwrite archived bytes. Listings are not atomic or independent
proof of content or consensus. Scheduling, durable queueing, and storage are
separate collector responsibilities.

The existing Archive integrity workflow automatically executes the offline
discovery regression tests through unittest discovery.
