# Redundant backup and recovery runbook

Keep a working archive and two independently administered preservation copies.
The public Galexie bucket is a collection source, not a backup under our
control. Testnet resets start separate data stores; preserve the exact
reset-specific keys, compressed exports, and serialized manifests. See the
[Galexie format](https://developers.stellar.org/docs/data/indexers/build-your-own/galexie/data-lake-format)
and [storage evaluation](durable-object-storage.md).

## Establish independent copies

1. Freeze a collection snapshot (stop writers or use a read-only snapshot).
   Retain the complete [independent pin catalog](independent-archive-digests.md)
   and its exact SHA-256 outside both preservation accounts. Record the
   catalog digest, date, object count, bytes, and expected reset coverage.
   A missing catalog entry is not evidence that history never existed.
2. Configure one hot preservation location (e.g. B2) and a separate provider
   and administrative account for the second (e.g. R2 or S3). Keep recovery
   credentials offline and separate from the collector; configure MFA,
   least-privilege writers, read-only recovery access, retention protection,
   billing alerts, and sufficient recovery funds. Keep the catalog and
   credentials recoverable if either provider account disappears. Do not
   store credentials in this repository.
3. Create a verified candidate from the frozen source on a different volume.
   With a trusted catalog and its independently retained digest:

```sh
python3 tools/replicate-archive.py ./backups /mnt/preservation/candidate \
  --pins /trusted/pins.json --expected-pins-sha256 "$PIN"
```

The destination must not exist, and its parent must exist and be controlled
by the operator. The command streams only catalogued artifact/manifest
pairs, preserves their paths and exact bytes, verifies both source and
destination, and exits nonzero on failure. It removes a failed candidate
on ordinary exceptions; after a hard kill or power failure, treat any
remaining candidate as incomplete until independently verified. It is not
a filesystem snapshot or a cloud durability guarantee. Never run it in
a directory writable by untrusted users.

4. Upload that candidate to separate immutable snapshot prefixes identified
   by the catalog digest. For example, with two already configured **hot**
   rclone remotes and their independently administered buckets:

```sh
rclone copy --immutable /mnt/preservation/candidate "hot:archive/snapshots/$PIN"
rclone copy --immutable /mnt/preservation/candidate "secondary:archive/snapshots/$PIN"
```

Check the exit status of each command separately. Never use sync, move, or
automatic deletion. Keep prior snapshot prefixes and catalog versions;
--immutable is a client-side guard, not provider-enforced object lock.
For cold storage, follow the provider's restore/tier workflow before
readback and budget for retrieval, temporary copies, and egress.
Keep prior snapshot prefixes and catalog versions. Completed archive objects
and verified preservation copies are retained indefinitely; do not enable
lifecycle expiration. See the [backup retention policy](backup-retention.md)
for archive, database, and infrastructure backup schedules.

5. Download each copy into a separate, empty staging directory and verify
   the complete catalog independently, not only provider ETags:

```sh
rclone copy --immutable "hot:archive/snapshots/$PIN" /mnt/recovery/hot-candidate
python3 tools/archive/pins.py /mnt/recovery/hot-candidate \
  --pins /trusted/pins.json --expected-pins-sha256 "$PIN"

rclone copy --immutable "secondary:archive/snapshots/$PIN" /mnt/recovery/secondary-candidate
python3 tools/archive/pins.py /mnt/recovery/secondary-candidate \
  --pins /trusted/pins.json --expected-pins-sha256 "$PIN"
```

Only record a snapshot as redundant after both readbacks succeed. Keep
reports with the catalog digest, provider and prefix, timestamp, bytes,
verification result, and operator. Do not publish an incomplete candidate
or delete the only verified copy.

## Recover from loss or corruption

1. Stop publication/collection to the affected root; isolate it without
   modifying or deleting its evidence. Retrieve the last independently
   trusted catalog and catalog digest, not a freshly computed expected hash.
2. Download the corresponding snapshot prefix from one surviving provider
   to a fresh directory. For Glacier or another offline tier, request a
   restore first, wait for availability, and record the restore window.
   Verify the downloaded candidate with the pin verifier. If verification
   fails, quarantine it and try the independent copy; do not regenerate
   missing manifests or change the expected hashes to make a restore pass.
3. Use the verified candidate as the source of a new working archive:

```sh
python3 tools/replicate-archive.py /mnt/recovery/hot-candidate ./restored-backups \
  --pins /trusted/pins.json --expected-pins-sha256 "$PIN"
python3 tools/testnet/archive.py audit ./restored-backups --verify-sequences
```

Check both exit statuses. Compare coverage with the retained inventory,
   and document unpinned/newer data and historical gaps separately. Byte
   verification is not consensus authentication; sequence auditing adds
   structural verification, not independent consensus evidence.
4. Switch the serving/collection configuration only after successful
   verification. Retain the failed source and reports until reviewed.
   Rebuild the lost preservation copy in a separate failure domain, then
   independently read back and verify it before declaring redundancy restored.

## Operating cadence and acceptance

- After every collection snapshot, replicate and verify both copies. Alert
  on failure, missing objects, or a stale last-successful snapshot.
- Monthly, restore a representative reset-specific subset using an
  independently retained catalog for that subset. Quarterly, perform a
  full snapshot recovery into fresh storage from each provider in turn.
  Record elapsed time, verified coverage, and actual cost, and test access
  without the primary account. A reasonable initial target is a verified
  snapshot within 24 hours of capture and full recovery within 72 hours,
  subject to measured archive size, transfer rates, and cold-tier delays.
- Treat these as proposed operational targets, not measured service levels.
  CI exercises the local copy/restore path, including loss of the primary,
  corrupt replicas, tampered catalogs, and failed destination writes.
  Actual remote provisioning, readbacks, alerting, and recovery drills
  require operator-owned storage accounts and are not performed by CI.
