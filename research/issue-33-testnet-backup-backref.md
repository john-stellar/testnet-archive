# Issue #33 — reliable Stellar Testnet backup backreferences

**Status:** reproducible *local-byte* reference implemented; independent chain-authenticity proof and the meaning of “round 44 / Cassandra contrar” remain unresolved. This is research and an offline utility, **not** a deployed backup service or an assertion that older testnet data can always be recovered.

## Findings

1. A Stellar Testnet reset starts a new chain history and clears existing accounts, transactions, smart-contract state, and historical data from Stellar Core, Horizon, and Stellar RPC. Old transaction IDs or ledger numbers alone cannot identify an artifact across resets. [Stellar network documentation](https://developers.stellar.org/docs/networks#testnet-and-futurenet-data-reset)
2. Stellar's public AWS ledger data lake uses a **distinct prefix for each Testnet reset**: `s3://aws-public-blockchain/v1.1/stellar/ledgers/testnet/<reset-date>`. Some earlier prefixes lack `.config.json`; exporters may use `.xdr.zstd` rather than `.xdr.zst`. There is **no guarantee every historical range has been published**, and an archive's oldest available ledger must be checked. [Galexie data lake format](https://developers.stellar.org/docs/data/indexers/build-your-own/galexie/data-lake-format)
3. Galexie objects are Zstandard-compressed `LedgerCloseMetaBatch` XDR, with object-key ledger ranges and metadata identifying the network, ledger bounds, and protocol version. Consult the applicable `.config.json` before calculating a batch key, rather than assuming one fixed layout. [Galexie format and SEP-54 reference](https://developers.stellar.org/docs/data/indexers/build-your-own/galexie/data-lake-format)
4. **Object checksums are not proof of canonical Stellar history.** SEP-54's data format does not itself prove that records were closed by consensus; a separate trusted validator checkpoint/hash, verified replay, or comparable consensus-rooted evidence is required for that stronger claim. [Data integrity section](https://developers.stellar.org/docs/data/indexers/build-your-own/galexie/data-lake-format#data-integrity) · [Stellar Core history verification](https://github.com/stellar/stellar-core/blob/master/docs/quick-reference.md)
5. If independently archiving, node operators must not have multiple nodes publish to the *same* writable history archive; each publisher needs its own archive, with backfilling and verification managed separately. [Publishing history archives](https://developers.stellar.org/docs/validators/admin-guide/publishing-history-archives)

## Research handoff — 2026-12-05 (checklist-0037)

Tracking issue: https://github.com/JFWooten4/agenda/issues/33

The original request is “I need round 44 references for the impossibility of Cassandra contrar.” It does not specify a reset, contract ID, transaction hash, or the proposition to prove. The archive work establishes a method for recovering and checking surviving evidence; it does not resolve that proposition.

### Findings and evidence

- The [dated public inventory](galexie-reset-inventory.md) observed four reset prefixes (2025-06-18, 2025-08-14, 2025-12-17, and 2025-12-18). This is prefix discovery, not complete ledger coverage; use the [gap discovery procedure](historical/historical-gaps.md) for a target range.
- The [historical regression fixtures](../tests/live/live_historical_regression.py) pin two previously downloaded public single-ledger objects: reset 2025-06-18, ledger 983500, and reset 2025-12-17, ledger 14926. Their original capture is recorded in [Historical samples run 47557497420](https://github.com/john-stellar/testnet-archive/actions/runs/47557497420). The regression checks compressed digests, decoded records, and recomputed header hashes; these samples are not evidence of a Cassandra transaction or proof of coverage between them.
- The [checkpoint source survey](historical/historical-checkpoint-hashes.md) obtained no independently trusted historical checkpoint for the four listed resets. The [validator archive probe](validator-history-archives.md) recorded HTTP 403 on all three state documents and six checkpoint-63 ledger/SCP requests on December 5. This is inconclusive about retention, not proof of destruction. The [older-reset limitations](older-reset-verification-limitations.md) describe the distinction between byte integrity, chain consistency, and consensus authenticity.
- SCF Round 44 is a plausible interpretation of “round 44,” not an established identification. Stellar Raven's Scout round-coverage lookup reported that the [SCF Round 44 award page](https://communityfund.stellar.org/awards/rec4FnYypcsKpBRB4) was ended, with 46 listed awards as of its December 3 source read. On December 5, Raven's Lumenloop funding searches for Cassandra (with and without the round-44 filter) returned no matching records; its project search returned only unverified semantic matches. Scout's Cassandra contract query returned no rows in its **mainnet** contract registry, which cannot rule out a historical Testnet contract. These are source-scoped negative results, not proof that Cassandra does not exist or that SCF is the intended round.

### Outstanding limitations and next evidence

| Question | Status | Evidence needed |
| --- | --- | --- |
| What is round 44? | SCF candidate only | Original round reference or submission identifier |
| What is Cassandra contrar, and what is claimed impossible? | Unresolved | Exact contract/project reference and statement of the proposition |
| Which historical records support the proposition? | No target transaction or contract identified | Reset identity, contract/account ID, transaction hash or ledger interval, and relevant invocation/state evidence |
| Is the target history complete and authentic? | Unknown coverage; consensus unverified | Reset-specific object inventory, verified decoded records, independent checkpoint or sufficient historical quorum evidence, and relevant transaction/result/state commitments |

Once the target identifiers are established, collect only the relevant reset-specific objects, preserve original bytes and manifests with independently retained digests, verify the record sequences and header linkage, and compare with a trusted same-reset anchor where available. Report missing ranges and failed checks separately from unverified evidence. Neither a negative index search nor a checksum match establishes impossibility. Keep the tracking issue open for the unresolved research question.

## Stable reference shape

Store the reference next to (or separately from) the actual exported bytes, **outside this public issue-tracker repository**. Never commit secrets, private keys, or potentially sensitive transaction datasets here. A minimum backreference records:

| Field | Purpose |
| --- | --- |
| `network_passphrase`, `network_id` | Distinguish Stellar Testnet from other networks |
| `reset_date` | Disambiguate identical ledger numbers across resets |
| `ledger_range.first` / `.last` | Identify the covered ledgers |
| `source_uri` | Record the exact object or original export location (optionally include S3 version ID elsewhere) |
| `artifact_sha256`, `artifact_size_bytes` | Detect byte changes to the *saved file* |
| `captured_at_utc` | Timestamp local capture, not necessarily the ledger-close time |
| External trusted checkpoint/ledger hash | **Still required** if asserting consensus authenticity, not supplied or checked by this utility |

Pin both the artifact SHA-256 and the exact manifest SHA-256 somewhere independent and immutable, or sign the manifest. Pinning only the artifact digest cannot detect changes to the recorded reset date, ledger range, or source URI. Neither digest establishes consensus authenticity.

## Offline helper (standard-library Python, no network access)

After obtaining an export from a **verified reset-specific path**, make a manifest for the exact compressed bytes you saved:

```sh
python3 tools/testnet/testnet_backref.py capture ./batch.xdr.zst \
  --reset-date YYYY-MM-DD \
  --source-uri 's3://aws-public-blockchain/v1.1/stellar/ledgers/testnet/YYYY-MM-DD/<partition>/<batch>.xdr.zst' \
  --first-ledger 2 --last-ledger 63 \
  --out ./batch.backref.json

python3 tools/testnet/testnet_backref.py verify ./batch.xdr.zst \
  --manifest ./batch.backref.json \
  --expected-sha256 '<digest-pinned-independently>' \
  --expected-manifest-sha256 '<manifest-digest-pinned-independently>'

python3 -m unittest discover -s tests -t . -v
```

The ledger numbers and file name in this **illustrative** command are placeholders; derive them from the actual selected batch and configuration. The helper never downloads an object, decodes XDR, validates the ledger coverage, authenticates the source, signs the manifest, checks S3 versioning, or asserts a canonical chain. A successful run only verifies that locally stored file bytes agree with the manifest (and, if supplied, an independently obtained SHA-256).

## Further verification needed before calling this a reliable historical proof

- Resolve the target Testnet **reset date**, exact ledger/transaction range, and any requested “round 44” identifier. A round number must **not** silently be interpreted as a Stellar ledger sequence or checkpoint.
- Resolve what **“Cassandra contrar”** refers to: a named contract, a Cassandra-backed service, or something else. The issue text does not identify a verifiable claim of impossibility; no such claim is established here.
- Verify the target object actually exists in the specific reset prefix; independently capture the exact object key, ETag/version ID if applicable, and SHA-256. Note that an S3 ETag is **not reliably a SHA-256**.
- If the goal is legal/technical proof rather than repeatable bytes, obtain and cross-check an independently trusted ledger/checkpoint hash (and/or perform verified replay); retain evidence of validation.
- Test a real export and its decoded ledger bounds against the recorded manifest before using this for production-quality preservation. The included unit tests exercise byte and manifest validation, not canonical history.

## Primary references

- [Stellar network identities and reset semantics](https://developers.stellar.org/docs/networks)
- [Stellar Galexie data lake: key format, reset-specific prefixes, integrity limitation](https://developers.stellar.org/docs/data/indexers/build-your-own/galexie/data-lake-format)
- [Stellar validator history archive administration](https://developers.stellar.org/docs/validators/admin-guide/publishing-history-archives)
- [Stellar Core command-line history and archive verification](https://github.com/stellar/stellar-core/blob/master/docs/quick-reference.md)
- [Stellar Core archive configuration examples](https://github.com/stellar/stellar-core/blob/master/docs/stellar-core_example.cfg)
- [Stellar testnet/futurenet reset automation guide](https://developers.stellar.org/docs/build/guides/basics/automate-reset-data)
