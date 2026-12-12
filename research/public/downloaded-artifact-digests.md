# Independently verify downloaded artifact digests

Production acceptance requires more than a successful download, an ETag, or a
digest copied from the server. Retain the expected SHA-256 of the independent
`stellar-testnet-archive-pins-v1` catalog through a separate trusted channel
before retrieving the artifact. Obtain the catalog and the exact reset date
and original partitioned key from that independent record. Never derive the
expected digest from the download being tested.

Save the original compressed response from the
[public artifact endpoint](artifact-downloads.md) or permanent publication
origin without decompressing or otherwise modifying its bytes. On a separate
machine, from the repository root, run:

```sh
python tools/archive/verify-download.py downloaded.xdr.zst \
  --reset-date 2026-08-14 \
  --key FFFFFFFF--0-15/FFFFFFFD--2-3.xdr.zst \
  --pins independently-retained-pins.json \
  --expected-pins-sha256 "$INDEPENDENT_CATALOG_SHA256"
```

The dates and key are illustrative; substitute an actually published
reset-qualified identity. The environment variable must contain the previously
retained catalog digest, not a digest computed from a newly retrieved catalog.
The command reads the saved artifact in bounded chunks and authenticates the
catalog before looking up its exact reset/key pair. It does not require a
server, index, manifest download, or storage credentials. A changed catalog,
missing pin, missing file, empty artifact, or digest mismatch exits nonzero.
No server-supplied digest is used as the independent expectation.

Retain the JSON report with the acceptance record (including the acquisition
URL and UTC time recorded separately). Require exit zero and
`pinned-byte-match` for every selected original; repeat for distinct resets
that contain the same relative key where available. A mismatch is a failed
acceptance check, not a reason to update the independent pin. Investigate and
retry from an independently validated source.

The report establishes equality to the retained compressed-byte digest, not
manifest integrity, XDR decoding, completeness, or consensus authenticity.
The existing archive pin verifier checks both artifacts and manifests for
a complete backup. Synthetic CI tests exercise local downloaded bytes,
corruption, truncation, reset isolation, and coordinated catalog replacement;
they do not assert that any production artifact is currently available.
