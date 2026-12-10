# Provider-independent object storage

The Python `tools/object/object_storage.py` module defines a structural `ObjectStorage` protocol. Archive callers use portable slash-delimited, reset-qualified relative keys, not buckets, URLs, or provider SDK types. The existing pinned replication command now transfers bytes through this contract while retaining independent source and destination verification and its exclusive new-directory behavior.

| Operation | Contract |
| --- | --- |
| `head(key)` | Return immutable key and byte-size metadata; missing objects raise `FileNotFoundError`. |
| `open(key)` | Return a binary readable stream, closed by the caller. |
| `put(key, source)` | Consume a binary stream from its current position without closing it; publish a complete new object or raise. Existing keys raise `FileExistsError`, even if their bytes match. |
| `list(prefix="")` | Iterate object metadata matching the literal key prefix; empty prefix lists all objects. Ordering is not guaranteed. |

Keys must not contain traversal, empty or dot components, backslashes, control characters, or reserved staging components beginning with `.object-stage-`. Use noncolliding object paths (no key may also be another key's directory prefix). There is deliberately no overwrite or delete method. Provider failures must not be represented as empty listings or missing objects unless absence is known. A listing is not a consistent snapshot of concurrent writes.

`LocalObjectStorage` is the first adapter, for an existing trusted root on a filesystem supporting hard links. It streams into an exclusive temporary file in the destination directory and publishes with a no-replace hard link, rejecting symlinks and non-regular objects. A failed stream is cleaned up; a process killed mid-write may leave reserved staging files, excluded from listings. It is not a hostile-directory sandbox, a power-loss durability guarantee, or a substitute for off-host backups. Use trusted directories as required by the recovery runbook.

`copy_objects(source, destination, keys)` transfers selected objects without knowing the implementation. A failure leaves previously completed objects in place; the replication command removes only its own newly created failed candidate. A size, provider ETag, or successful write is not independent integrity evidence. Continue to verify both artifact and manifest bytes against independently retained pins before publishing a snapshot.

Future cloud adapters should translate absence, conditional create conflicts, pagination, and streaming into this contract. Use provider-enforced conditional creation, including multipart completion if needed; a non-atomic existence check followed by an ordinary upload is insufficient. Cold-tier restore and provider retention controls are separate capabilities. Credentials, provider selection, remote configuration, live bucket tests, and cloud adapters are outside this change.
