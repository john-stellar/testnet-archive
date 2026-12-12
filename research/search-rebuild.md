# Rebuild searchable records from retained exports

Search indexes are derived, disposable data. Preserve the original compressed
Galexie exports, their exact backreference manifests, and an independently
retained [pin catalog and digest](independent-archive-digests.md), not just a
database or a previously generated index. Restore the originals first if
necessary using the [recovery runbook](backup-recovery.md).

On a frozen, operator-controlled archive snapshot, install the existing Python
dependencies and rebuild into a new directory under a trusted parent:

```sh
python3 -m pip install -r requirements.txt
python3 tools/rebuild-search.py ./restored-backups ./rebuilt-search \
  --pins /trusted/pins.json --expected-pins-sha256 "$PIN"
```

The command reads exactly the independently pinned reset/key pairs, verifies
both original file digests and the canonical source identity, and uses the
existing search exporter to decode every ledger in sequence. It needs no
network, previous index, database, or production credentials. Unpinned files
are not included; select the intended snapshot catalog and compare expected
coverage separately. The compressed and decoded per-batch limits default to
1 GiB and 4 GiB, respectively, and can be adjusted using the corresponding
`--max-compressed-bytes` and `--max-decoded-bytes` options.

Each output is an existing browser-compatible `stellar-testnet-search-v1`
index at `<reset>/<exact-source-key>.search.json`, preserving ledger sequences,
transaction hashes (including failed transactions), and typed G, M, and C
references. Each ledger also records the 32-byte hexadecimal commitments
`tx_set_hash` (LedgerHeader.scpValue.txSetHash) and `tx_set_result_hash`
(LedgerHeader.txSetResultHash). Open a ledger in the explorer to see both
for each source observation. These are recorded header values, not independently
recomputed commitments or a consensus proof. Existing v1 indexes without them
remain readable and display an unavailable message; regenerate from retained
XDR to populate the missing values. Identical source keys or transaction hashes
in different resets remain separate. Overlapping batches retain their separate provenance; the
report counts ledger occurrences, not unique ledgers, and does not resolve
conflicting historical observations. It does not assert consensus authenticity.

The deterministic `rebuild.json` receipt lists each index's path and SHA-256,
original artifact and manifest digests, and ledger count. Compare this receipt
against the expected pin catalog before switching to the rebuilt indexes.
Select the generated search files in the existing local browser workspace
(not the receipt); the browser's existing file size and selection limits
still apply. These are portable searchable records, not a restore of every
normalized PostgreSQL table.

The source remains untouched. A private per-batch copy prevents verification
and decoding from using different bytes. The command stages and syncs all
outputs before publishing a new directory; missing, corrupted, mislabelled,
or undecodable exports and ordinary write failures prevent publication.
It refuses existing destinations, including symlinks, and serializes
cooperating rebuilds with an exclusive lock. Do not run in a directory
writable by untrusted users or other noncooperating writers. If interrupted
by a hard kill, inspect hidden partial directories and locks before cleanup;
do not serve incomplete candidates. Keep the previous working indexes until
the candidate has been checked. Rebuilding against unchanged pinned bytes
produces the same files with the same decoder version. The existing Python
CI matrix tests recovery after index loss, deterministic output, cross-reset
identity, corruption, missing originals, limits, and publication failures.

## Compare against the prior publication

Before a disaster, preserve the exact published search indexes independently
of the working archive and database (with a trusted digest or equivalent
immutable snapshot record). After reconstruction, validate that retained
snapshot independently and compare it with the new candidate:

```sh
python3 tools/verify/published-ledgers.py /trusted/published-search ./rebuilt-search
```

Both directories must contain the complete matching snapshot scope, with
index filenames ending in `.search.json`. The offline comparison requires
identical reset/ledger identities, ledger and previous-ledger hashes, and
ordered transaction hash vectors. It also requires agreement on every
previously available transaction-set and result-set commitment; absent legacy
commitments are not treated as verified. Identical overlapping observations
are accepted, but conflicting observations, missing or extra ledgers, and
malformed hashes fail with a nonzero exit. Use separately retained trusted
publication bytes, not a baseline regenerated from the same recovery inputs.
The comparison does not authenticate consensus, verify unrelated index fields,
or restore the database. Do not switch publication until the comparison and
the original artifact/manifest verification both pass.
