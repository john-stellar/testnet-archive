# Checkpoint-based historical header verification

Run the offline verifier against collected Galexie backup manifests in ascending
ledger order. Supply a ledger-header SHA-256 obtained independently from a
trusted source for the specific Testnet reset. For example (replace the date,
ledger numbers, hash, and paths with actual independently verified values):

```sh
python3 tools/verify/verify_checkpoint.py \
  --reset-date YYYY-MM-DD --first-ledger 2 --checkpoint-ledger 127 \
  --checkpoint-hash '<independent 64-hex ledger-header hash>' \
  /path/to/first.xdr.zst.backref.json /path/to/last.xdr.zst.backref.json
```

Stellar history archives ordinarily end checkpoints at ledgers 63, 127, and so
on. The verifier also accepts any independently trusted ledger hash as an
anchor. It does not obtain or authenticate the pin itself. Preserve the pin and
its reset identity separately; a hash calculated from the same export is not
independent evidence.

The verifier validates local manifest identity, bytes, reset dates, declared
batch bounds, full canonical XDR records, and each ledger-header hash. It checks
previous-ledger hash links within and across batches from the requested first
ledger through the checkpoint. The first and last batch may extend beyond the
requested interval, but only the interval ending at the trusted hash is
reported as anchored. All supplied batches must decode completely; missing,
overlapping, reordered, or extraneous batches fail. The per-batch decoded byte
limit defaults to 4 GiB, with temporary disk storage for decoded bytes.

This verifies historical **headers**, conditional on external trust in the
checkpoint, and does not independently validate transaction sets against their
commitments, transaction results, execution metadata, bucket state, or SCP
signatures. It is not consensus replay. A successful result must not be treated
as proof of the authenticity of every byte of a LedgerCloseMeta export.
The unit tests construct synthetic header chains; they are not historical
checkpoint evidence.

To inspect a saved result, redirect the verifier's JSON output to a file and
select it under **Inspect checkpoint verification** on the Local tools page.
The viewer also accepts the independent checkpoint result in an ingestion
response. It displays only the reported reset, anchored interval, header count,
and checkpoint hash, or an explicit unavailable status. This is a report
viewer, not a verifier: the browser does not authenticate the report, repeat
the header checks, establish trust in the pin, or extend the claim to other
ledgers. Nothing is uploaded or published as hosted coverage.

Reference: [Stellar Core catchup options](https://developers.stellar.org/docs/validators/admin-guide/commands#catchup-options).
