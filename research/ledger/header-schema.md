# Ledger header database schema

The PostgreSQL migration creates `archive_ledger_headers`, keyed by reset date
and unsigned ledger sequence. A sequence or hash may recur across Testnet
resets, but each reset has a single row per sequence and a unique header hash.
The reset-qualified close-time index supports chronological range queries.

Store the exact canonical binary LedgerHeader XDR (not LedgerCloseMeta or
LedgerHeaderHistoryEntry), its SHA-256 digest, the previous-ledger hash, the
SCP close time in Unix seconds, and the protocol version. BYTEA preserves the
binary hashes and NUMERIC(20, 0) preserves the full unsigned 64-bit close-time
range. The complete XDR preserves fields not separately indexed, including
extensions. Use the existing ledger-header validator before inserting and
derive all projected fields from the same decoded header. Database constraints
check digest consistency and field ranges, not XDR structure or agreement of
the projected fields with the XDR. They do not establish chain continuity or
consensus authenticity.

The schema intentionally permits sparse historical coverage and does not
require a previous row to exist. Raw close metadata and object provenance
remain separate concerns. `tools/ledger/headers.py` extracts the exact
header fields from LedgerCloseMeta v0, v1, and v2 and verifies the embedded
header digest. `read_ledger_header(connection, reset_date, ledger_sequence)`
projects a retained ingestion row, checking canonical encoding and agreement
with its sequence and protocol version. Missing rows return None. The reader is read-only. The ingestion command's explicit
`--publish-headers` step populates the normalized table in bounded,
reset-qualified chunks from retained XDR; see [transactional ingestion](../transactional-ingestion.md).

See https://developers.stellar.org/docs/learn/fundamentals/stellar-data-structures/ledgers#ledger-headers.
