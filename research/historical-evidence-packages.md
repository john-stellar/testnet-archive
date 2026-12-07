# Reproducible historical evidence packages

Export a single archived Galexie batch together with its exact captured
backreference and a reproducible verification report. Use one package per
batch and preserve the package digests together for a multi-batch study.
This does not resolve the original round 44 or Cassandra research questions.

From the repository root (after installing the requirements):

```sh
python3 tools/evidence-package.py create batch.xdr.zst batch.backref.json evidence.zip
python3 tools/evidence-package.py verify evidence.zip --expected-sha256 '<independently retained package SHA-256>'
```

The ZIP contains exactly three members, in this order:

- `artifact.xdr.zst`: the unchanged original compressed bytes (including
  older .zstd inputs; the original name is retained in the manifest).
- `manifest.backref.json`: the exact captured manifest, including the reset,
  ledger range, original source URI, timestamp, and byte digest.
- `verification.json`: a canonical, sorted JSON report identifying the
  reset, network, source, ledger range, both SHA-256 digests, and verification
  scope. The report is generated only after byte and XDR sequence checks.
  Version 2 records the versioned verification algorithm, verifier version,
  and installed Python, Stellar SDK, xdrlib3, and zstandard versions.

The ZIP uses stored members with fixed timestamps and permissions; neither
the input location nor export time enters the output. The same exact input
bytes and verification software versions generate the same package and
SHA-256. Recapturing a manifest or changing software versions can change the
package digest. Save the repository revision alongside the digest for later
replay. The browser's byte-only reports instead identify the browser verifier
and any available low-entropy browser version; Web Crypto's implementation
version is unavailable. Retain the digest independently (for example,
in a signed research record); a digest obtained from the package itself is
not independent evidence.

The verifier checks the package digest when supplied, rejects unexpected
members, independently repeats the byte and decoded sequence checks, and
requires all evidence claims and canonical report encoding to match. Legacy
v1 reports remain readable without historical version metadata. The original
v2 software versions are recorded claims, not independently authenticated;
the replay result separately records the actual current verifier versions.
A valid package without an external
pin establishes internal consistency only. Even a pinned package does not
authenticate the source, independently anchor ledger hashes in consensus,
prove complete history, or resolve a missing batch. Keep independently
trusted checkpoint evidence separately when making stronger claims.

The commands are offline, process only the explicitly named inputs, and
refuse to overwrite an existing package. Use an account-controlled directory
and do not pass private files or credentials. The default compressed batch
limit is 1 GiB, and decoded limit is the archive verifier's default; adjust
with `--max-artifact-bytes` and `--max-decoded-bytes` as needed. The ZIP
stores the already-compressed artifact unchanged, so reserve disk space for
temporary copies. Do not commit generated packages or archived data.
