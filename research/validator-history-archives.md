# Validator history archives and SCP evidence

Consensus authenticity (checklist-0013), investigated 2026-12-05.

## Public archive candidates

The [Stellar network documentation](https://developers.stellar.org/docs/networks#network-comparison)
lists three SDF Testnet archives, associated with the three Testnet validators in
the [Core configuration](https://github.com/stellar/stellar-core/blob/master/docs/stellar-core_testnet.cfg):

| Validator alias | HTTPS archive root |
| --- | --- |
| sdftest1 | `https://history.stellar.org/prd/core-testnet/core_testnet_001` |
| sdftest2 | `https://history.stellar.org/prd/core-testnet/core_testnet_002` |
| sdftest3 | `https://history.stellar.org/prd/core-testnet/core_testnet_003` |

These are documented candidates, not independently confirmed historical coverage.
All three belong to SDF and are not three independent organizational trust
anchors. The Go SDK also [lists these roots](https://pkg.go.dev/github.com/stellar/go-stellar-sdk/network).
They contain no reset identifier. The
[reset guide](https://developers.stellar.org/docs/build/guides/basics/automate-reset-data)
says resets clear historical data; do not infer that any of the four
[observed Galexie reset prefixes](galexie-reset-inventory.md) has retained SCP
history merely because an identically numbered checkpoint is reachable.

Direct retrieval of the three root state documents was unavailable in the
research session. No historical SCP file, independent operator archive, or
reset-specific validator key/quorum snapshot has been confirmed here. This is
not evidence that none exists.

## Reproduce the availability survey

From the repository root, run:

```sh
python3 tools/scp_archive_probe.py > scp-archive-observations.json
```

The Archive integrity workflow also runs this probe and prints the report.
It reads each root's `.well-known/stellar-history.json`, reports its advertised
checkpoint and any network passphrase, and checks both ledger and SCP files at
checkpoint 63 and the advertised checkpoint, if valid. For example,
`scp/00/00/00/scp-0000003f.xdr.gz` is the first normal checkpoint path.
A bounded range GET observes at most one body byte; a 200 or 206 with a byte
is only a reachability observation, not verification of the file. A 404 means
that request returned not found; other HTTP errors, invalid state, and transport
errors are inconclusive. The probe follows no redirects and does not download
complete checkpoint files. The first/last samples do not prove intermediate
coverage, even when both are available. Preserve reports outside the repository.

On 2026-12-05 at 19:10 UTC, the [live CI probe](https://github.com/john-stellar/testnet-archive/actions/runs/47558005192/job/145792577873) recorded HTTP 403 for all three root state documents and all six checkpoint-63 ledger/SCP requests. No latest checkpoint could be discovered, and no SCP bytes were observed. The result is inconclusive about historical retention; it establishes only that these requests were denied from that runner at that time.

## What evidence to collect next

- For a target reset, identify a historical archive or independently retained
  checkpoint hash with provenance dating to that reset. Match the ledger header
  hash, sequence, and close time against Galexie, rather than trusting a URL or
  sequence alone. A network passphrase identifies Testnet but not its reset.
- Core history uses checkpoint paths such as
  `ledger/aa/bb/cc/ledger-XXXXXXXX.xdr.gz` and
  `scp/aa/bb/cc/scp-XXXXXXXX.xdr.gz`, with eight lowercase hexadecimal digits
  for the checkpoint ledger (normally 63 modulo 64).
  The [archivist format reference](https://docs.rs/stellar-archivist/latest/stellar_archivist/history_format/index.html)
  documents these file types.
- The [ledger XDR](https://github.com/stellar/stellar-xdr/blob/main/Stellar-ledger.x)
  defines SCPHistoryEntry with ledger sequence, envelopes, and quorum sets.
  Quorum sets can be referenced from earlier records in the same file.
  LedgerCloseMeta also has a variable-length scpInfo field; its existence in the
  schema does not guarantee any envelopes were populated in a particular export.
  Inspect actual records before claiming availability.
- The [SCP XDR](https://github.com/stellar/stellar-xdr/blob/main/Stellar-SCP.x)
  defines signed envelopes and externalize statements. Verify signatures in the
  Testnet network domain, match the slot and externalized StellarValue to the
  header's scpValue, and resolve the referenced quorum-set hashes. One signed
  envelope or even multiple signatures alone does not prove a trusted quorum:
  obtain a historically appropriate trusted validator configuration and evaluate
  quorum evidence. Do not assume today's keys or quorum topology applied then.
- Prefer a trusted checkpoint hash independently captured from a live validator
  and retained with its reset identity, and verify the ledger hash chain back
  from that anchor. Core documents this approach in its
  [history verification commands](https://github.com/stellar/stellar-core/blob/master/docs/quick-reference.md).
  Agreement between untrusted copies is corroboration, not a consensus proof.

Availability investigation is separate from implementing signature verification,
quorum validation, or anchoring historical ledger hashes. No result of this probe
should upgrade an export's authenticity status.
