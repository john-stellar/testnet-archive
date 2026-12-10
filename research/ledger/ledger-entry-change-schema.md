# Ledger-entry change tables

The version-controlled PostgreSQL migration preserves the original ordered
LedgerEntryChanges vectors from LedgerCloseMeta. It is an archive of
observations, not a materialized current-state table or a net-change summary.

- `ledger_entry_change_streams` identifies a vector by reset date, ledger
  sequence, and zero-based stream index assigned deterministically by the
  decoder. Its source locator distinguishes fee processing, transaction
  changes before and after operations, operation changes, post-transaction
  fee processing, and upgrade changes. Transaction, operation, and upgrade
  positions are zero-based within their respective source vectors. A unique
  constraint prevents two stream rows from representing the same locator,
  even when some positions are NULL. Empty vectors can be retained.
- `ledger_entry_changes` preserves every original change at its zero-based
  position within the stream, including repeated keys and state observations.
  The discriminator follows LedgerEntryChangeType: 0 created, 1 updated,
  2 removed, 3 state, and 4 restored. State observations are not writes.
  Removed changes carry the exact LedgerKey, while other arms carry an
  entry. Preserve the complete change union XDR, not just its entry body.
- Store the canonical LedgerKey XDR derived from each change and retain its
  generated SHA-256 digest for efficient reset-qualified history queries.
  Compare the exact key bytes in addition to the digest; the digest is
  an index accelerator, not a substitute for key equality.

The ledger position bounds match the unsigned 32-bit protocol representation
and exclude ledger 1, consistent with the archive's ingested Galexie ranges.
The database checks source locator shape, reset and position uniqueness,
stream parent identity, byte alignment, discriminator agreement, and exact
removed-key agreement. It does not decode arbitrary LedgerEntry XDR, verify
key derivation for entry-bearing arms, prove a ledger hash, or enforce
contiguous positions. The importer must decode and validate the XDR against
the enclosing verified ledger, preserve original ordering and source
positions, and insert complete vectors and rows within the existing batch
transaction. Stream ordinals are deterministic archive positions, not a
claim about a global execution ordering across all metadata phases.

Run the migration with the private archive schema as its trusted search path
using the [migration runner](../database/database-migrations.md). Grant only SELECT and
INSERT on these two tables to the ingestion role when ready to populate them.
Keep API access separate until a reviewed public projection exists. The
existing local SQLite catalogs and raw ledger ingestion are unchanged. The
private extractor in `tools/ledger/ledger_changes.py` projects all available original
change vectors from decoded LedgerCloseMeta versions 0–2 and TransactionMeta
versions 0–4. For each transaction processing position it emits the fee,
before (when present), operation, after (when present), and post-application
fee vectors (close metadata v2), followed by upgrade vectors. Empty vectors,
state observations, restored entries, and duplicate keys remain distinct.
All ten supported entry types derive their canonical key from their identity
fields; removed entries retain their supplied key. Eviction key lists are not
LedgerEntryChanges vectors and are not converted into fabricated changes.
`read_ledger_changes` validates the retained ledger's canonical encoding,
sequence, and protocol version, and returns None for an absent ledger or an
empty tuple when no vectors were recorded. Population of normalized tables
and public query endpoints remain separate work.

CI applies the entire migration sequence in a disposable PostgreSQL database
and tests exact reset-qualified history, duplicate and orphan rejection,
source locators, all five change discriminants, and malformed XDR framing.
No production service or credentials are accessed.

Protocol context: [Retrieve ledger entry changes within a range](https://developers.stellar.org/docs/data/indexers/build-your-own/ingest-sdk/examples/changes).
