# Independent historical checkpoint hashes

Research record for checklist-0012 (consensus authenticity), 2026-12-05.

## Findings

An internally consistent Galexie batch is not an independently authenticated chain. A ledger header commits to its previous header and other ledger data; a trusted later header hash therefore anchors an unbroken, correctly verified earlier header chain in the **same reset**. It does not by itself prove that every auxiliary field in LedgerCloseMeta is authentic.

Stellar Core's [verify-checkpoints command](https://github.com/stellar/stellar-core/blob/master/docs/software/commands.md#command-line-interface) is the preferred source of reference hashes: it observes a checkpoint hash through live consensus and verifies preceding history, emitting a JSON array of ledger-number/hash pairs. Its `--history-ledger` and `--history-hash` options instead accept an externally trusted anchor; supplying a hash calculated from the archive under examination is circular. Stellar's [ledger header documentation](https://developers.stellar.org/docs/learn/fundamentals/stellar-data-structures/ledgers#ledger-headers) explains the backward hash chain.

### Source survey

| Source | Evidence obtainable | Limitation |
| --- | --- | --- |
| Stellar Core observing Testnet consensus | Consensus-rooted checkpoint hash and verified earlier checkpoint list | Must use the correct network, independently configured trusted quorum, and capture before reset; live consensus does not authenticate an extinct reset. |
| Validator history archives | Checkpoint ledger-header XDR, and optionally SCP history | Separate from the Galexie export format, but not automatically independent of its operator or rooted in consensus. A preserved archive must be identified by reset and verified against trusted evidence. |
| Independent validator/operator backups or signed attestations | Preserved checkpoint list, archived headers, or SCP evidence | Request original timestamped records, operator identity, quorum configuration, and provenance; no such historical record was obtained in this survey. |
| Horizon ledger endpoint | Ledger sequence, close time, and hash | A provider observation, not a quorum proof. Normal Testnet reset clears history; a current response for a reused sequence must not be assigned to an older reset. |
| Explorer/indexer snapshots or dated public logs | Potential corroborating historical ledger hash | Confirm independent ingestion, exact network/reset, and original capture date; an example, transaction hash, bucket hash, or copied Galexie hash is not a checkpoint pin. |

The [official network documentation](https://developers.stellar.org/docs/networks) identifies three SDF Testnet archives, also listed in the [Go SDK network package](https://pkg.go.dev/github.com/stellar/go-stellar-sdk/network#pkg-variables):

- `https://history.stellar.org/prd/core-testnet/core_testnet_001/`
- `https://history.stellar.org/prd/core-testnet/core_testnet_002/`
- `https://history.stellar.org/prd/core-testnet/core_testnet_003/`

These are three archives, not three independently administered trust authorities. Their URLs have no reset identifier. A conventional checkpoint at ledger 63 has path `ledger/00/00/00/ledger-0000003f.xdr.gz`; a successful download alone would not establish which reset it belongs to. Checkpoints normally end at sequences congruent to 63 modulo 64; see [history archive publishing](https://developers.stellar.org/docs/validators/admin-guide/publishing-history-archives). The history state JSON describes the archive's current state and bucket hashes, not an independently pinned ledger-header digest.

The [Horizon ledger endpoint](https://developers.stellar.org/docs/data/apis/horizon/api-reference/retrieve-a-ledger) is a useful cross-check for a named sequence. [Blockdaemon's retention documentation](https://docs.blockdaemon.com/docs/historical-data) explicitly limits Testnet Horizon history to the latest reset. The official network documentation states that resets clear historical data from Core, Horizon, and RPC. Public StellarExpert [API documentation](https://stellar.expert/api-docs) identifies a Testnet namespace, but does not establish availability of any specific extinct reset or independence from Galexie.

### Results by discovered prefix

The dated [reset inventory](../galexie-reset-inventory.md) identifies these four prefixes. Searches of the official documentation, Stellar ecosystem research, and public indexed checkpoint/ledger-hash references did not yield a qualifying published historical hash. Attempts to inspect the SDF archive's well-known history state and Horizon's ledger 63 through the research browser were inaccessible; this is a retrieval limitation, not evidence that those endpoints are down or that no operator retains old archives.

| Reset prefix | Independently verified historical checkpoint hash |
| --- | --- |
| 2025-06-18 | Not obtained |
| 2025-08-14 | Not obtained |
| 2025-12-17 | Not obtained |
| 2025-12-18 | Not obtained |

No hash is promoted to trusted status, including for the newest listed prefix: the live chain's reset identity has not been established by this survey. These are negative research results, not proof that independent historical evidence does not exist.

## Reproducible collection procedure

1. Before each reset, configure a separate Stellar Core instance for Testnet using independently reviewed validator public keys, quorum configuration, and history sources. Run `stellar-core verify-checkpoints --conf <testnet-config> --output-filename <reset-date>-checkpoints.json` while that reset is live. Consult the installed Core version's help for configuration options. Keep the output, Core version, public quorum configuration, observed checkpoint close time, and UTC capture time outside the archive being verified. Sign or independently timestamp the record and preserve it before the reset. Never include validator secret keys.
2. For a retired reset, request a previously captured list or original checkpoint/SCP material from SDF and independent operators. If a trusted terminal hash already exists, run `stellar-core verify-checkpoints --conf <historical-archive-config> --history-ledger <sequence> --history-hash <trusted-hash> --output-filename <reset-date>-checkpoints.json` against the preserved same-reset history. Do not substitute a current live archive for historical data.
3. Record the Testnet network ID, exact reset date (and supporting reset/close-time evidence), ledger sequence, canonical 32-byte header hash as 64 hexadecimal digits, source URI/operator, original observation time, retrieval time, evidence digest, and verification method. Network ID alone does not distinguish resets.
4. Independently recompute SHA-256 of canonical LedgerHeader XDR, compare to the independently acquired pin at the identical sequence, and verify every previous-ledger link back to the desired range. A gap, mismatch, ambiguous reset, or missing pin means the affected range remains unanchored. A later disconnected range is not authenticated by an earlier pin.
5. Keep source observations separate from accepted consensus anchors. Agreement among untrusted copies or among sources with the same upstream is corroboration only. For signed SCP evidence, establish the historical quorum and verify the signed statements and their linkage to the header; an arbitrary signed message is insufficient.

This research does not implement checkpoint capture, pin validation, SCP verification, or replay. It defines the evidence to seek for those subsequent tasks. Until a qualifying anchor is recovered, historical verification must report internal consistency separately from consensus authenticity.
