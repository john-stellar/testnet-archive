# Consensus verification limitations for older Testnet resets

Scope: `checklist-0016`. This document describes what can be established from surviving historical evidence, not a claim that any particular reset has been authenticated.

## Reset-specific evidence

Testnet is periodically reset to genesis, clearing prior network state and historical data from the live services. Ledger sequences repeat, and the Testnet network passphrase is not a unique identifier for a reset. Always associate evidence with a reset date, a ledger sequence or inclusive range, and the exact source. Do not join hash chains across resets or use a current Testnet checkpoint to authenticate an earlier incarnation.

The [dated public Galexie inventory](galexie-reset-inventory.md) observed four prefixes on 2026-12-05. The following is an evidence assessment of that observation, not a new search of validator archives:

| Reset prefix | Public export discovery | Independent consensus anchor established by the inventory |
| --- | --- | --- |
| 2025-06-18 | Listed | None documented |
| 2025-08-14 | Listed | None documented |
| 2025-12-17 | Listed | None documented |
| 2025-12-18 | Listed | None documented |
| Earlier or other unlisted resets | Not established by this inventory | Unknown |

A listed prefix is not proof that every batch exists, that all listed objects are readable, or that the history is genuine. An absent prefix does not prove that all copies have been destroyed. A historical validator archive might have been overwritten, truncated, or retained separately; its actual reset identity and surviving checkpoint range must be established before relying on it. The table does not assert that independently trusted evidence is unavailable.

## What the surviving evidence can establish

| Evidence and check | Supported claim | Limitation |
| --- | --- | --- |
| Compressed object, manifest, and independently retained SHA-256 pins | The saved bytes and recorded metadata match the pinned copies | Does not authenticate the producer or consensus; ETags and download-time digests are not independent consensus anchors |
| Complete XDR decoding, sequence and range checks | Records are structurally valid and cover the checked range in order | Does not establish that validators agreed to those records |
| Recomputed header hashes and previous-ledger linkage | Headers form an internally consistent chain over the checked contiguous interval | A fabricated chain can also be internally consistent; a gap prevents linkage across it |
| Independently trusted, reset-specific checkpoint or ledger hash | Matching header and contiguous predecessor headers can be authenticated relative to that anchor, subject to its provenance and collision resistance | Does not authenticate later ledgers merely by extending the chain forward; does not bridge missing headers or automatically validate all metadata |
| Historical SCP evidence and historical validator/quorum information | May establish consensus for a slot under an explicit trust and quorum-intersection model | Signatures alone do not establish a trusted quorum, and the externalized value must be bound to the actual ledger data |

The [ledger record verifier](ledger/ledger-record-verification.md) and [header hash verifier](ledger/ledger-header-hash.md) describe structural checks. Header verification authenticates only the contents cryptographically committed to by the trusted header. Verify relevant transaction-set and result commitments separately, and use independently anchored state and protocol-correct replay where claiming state-transition validity. Not every field of a LedgerCloseMeta export is necessarily authenticated by the header hash alone.

## Evidence collection and reporting

1. Refresh the reset inventory and identify the target range and exact public object keys. Use the [gap report](historical/historical-gaps.md) to distinguish missing prefixes and internal gaps from an unknown terminal ledger. Do not infer a complete reset lifetime from the highest observed sequence.
2. Preserve available exports and manifests with independent digest pins. Decode the records, verify their sequences and header hashes, and check previous-ledger linkage within and between adjacent batches of the same reset.
3. Seek a contemporaneously retained validator history checkpoint, independently recorded ledger hash, or historical SCP envelopes with the corresponding quorum sets and trusted validator identities. Document the source, capture date, reset identity, exact sequence, hash, and basis for trust. Two mirrors of the same exporter are not independent evidence.
4. Compare the anchor to the recomputed header hash at the same sequence, then check every predecessor link back through the claimed interval. Record the actual authenticated bounds, not the entire reset. For any missing span or unanchored suffix, retain the weaker verification status; never fill missing data by assumption.
5. If checking SCP evidence, validate signatures in the correct network domain, distinguish the slot from the reset identity, establish the contemporaneous quorum assumptions, and bind the externalized value to the transaction set, prior state, and resulting ledger header using the applicable protocol rules. Current validator configuration cannot substitute for historical quorum information.

Report separate statuses for availability, byte integrity, structural/chain consistency, and consensus authenticity. Use "consensus unverified" when no suitable independent anchor or sufficient SCP evidence has been established, even if all local checks pass. Distinguish this from a failed check (such as a hash mismatch), which must be investigated and must not be labeled verified. Record unknown ranges and evidence gaps explicitly. A later discovery can improve the status without changing the original observations.

Do not describe an older reset as irrecoverable solely because the live network has reset or the public lake lacks an object. Equally, do not describe it as consensus-verified solely because the surviving export is well formed. The [provenance specification](issue-33-testnet-backup-backref.md) explains the existing local-byte reference and its limits.

## References

- [Stellar networks and reset semantics](https://developers.stellar.org/docs/networks#testnet-and-futurenet-data-reset)
- [Galexie data lake format and data integrity](https://developers.stellar.org/docs/data/indexers/build-your-own/galexie/data-lake-format#data-integrity)
- [Ledger headers](https://developers.stellar.org/docs/learn/fundamentals/stellar-data-structures/ledgers#ledger-headers)
- [Publishing and scanning validator history archives](https://developers.stellar.org/docs/validators/admin-guide/publishing-history-archives#scanning-an-archive)
- [Stellar Consensus Protocol and quorums](https://developers.stellar.org/docs/learn/fundamentals/stellar-consensus-protocol#quorum)
