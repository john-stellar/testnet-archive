# Cassandra reference in the original tracking issue

Research observation: 2026-12-05. Scope: checklist-0034; see [the original provenance research](issue-33-testnet-backup-backref.md).

## Primary evidence

[Tracking issue #33](https://github.com/JFWooten4/agenda/issues/33), opened September 2, 2026, reads:

> I need round 44 references for the impossibility of Cassandra contrar.

The issue has no comments or attached source, contract address, or transaction hash. Preserve the spelling rather than silently correcting it to “contract.”

Anke Liu's [SCF #44 Round Recap](https://medium.com/stellar-community/scf-44-round-recap-b5e8acd87045), dated July 24, 2026, describes the Neural Quorum Governance (NQG) community vote. The [NQG retrospective](https://medium.com/stellar-community/2-years-of-neural-quorum-governance-7bddd319a8cb), under Implementation & Code, explicitly links the Testnet contract used in SCF #44 and warns about periodic resets. Its published explorer target identifies this candidate:

- Network: Stellar Testnet.
- Contract ID: `CDGHLV3A4F2RY4IO26M4RAOVRGX2DVTZNVYUPZQ4GIQNAPGMT552KM5W`.
- [Published explorer reference](https://stellar.expert/explorer/testnet/contract/CDGHLV3A4F2RY4IO26M4RAOVRGX2DVTZNVYUPZQ4GIQNAPGMT552KM5W) (the explorer could not be retrieved during this investigation; the ID comes from the retrospective's link, not a live ledger response).

Neither publication identifies this contract as Cassandra. The [official SCF #44 awards page](https://communityfund.stellar.org/awards/rec4FnYypcsKpBRB4) also contains no matching name. Stellar Raven's Lumenloop funding searches for Cassandra, with and without the round-44 filter, returned no submissions; Scout's SCF proposal search returned adjacent semantic matches rather than an identified Cassandra reference. These are bounded search results, not proof that a Cassandra project or contract never existed. The issue could refer to the NQG contract, a different named contract, an off-chain service, or another concept.

## Disposition and archive implications

**Cassandra identity: unconfirmed.** The NQG deployment is a concrete research lead, not an attribution of the name Cassandra or a proof of impossibility. No reset epoch, ledger range, transaction, or independently authenticated state has been established for that name.

To resolve the reference, obtain a contemporaneous source explicitly connecting Cassandra to the intended round and identifying what is claimed impossible. If it is a Soroban contract, record its exact network, reset epoch, contract ID, relevant transaction or ledger bounds, and the claim to test. Locate and retain the corresponding historical export with its exact source key and independently pinned digests; verify decoded records and chain evidence separately. For an off-chain claim, identify and preserve the relevant non-ledger evidence instead. A missing live explorer entry after a reset does not establish impossibility or absence from historical archives.
