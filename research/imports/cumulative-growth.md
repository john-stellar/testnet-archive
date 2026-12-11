# Cumulative import history and storage growth

Re-run initialization to create the append-only growth history alongside the
existing committed ingestion statistics:

```sh
python tools/ledger/ingestion.py --initialize
python tools/ledger/ingestion.py --import-history
```

The command returns the cumulative logical batch count, compressed artifact
bytes, distinct reset-qualified ledger count, and retained close-meta XDR bytes,
along with the latest 100 growth entries. Use `--history-limit` (1–500) and
`--history-before` with the returned `next_before` cursor to inspect earlier
entries. Totals and entries share a single committed database snapshot for each
request. Concurrent inserts can commit out of identity allocation order; refresh
from the first page to discover newly committed entries.

Each growth entry describes only newly inserted records from a successful
transaction. Exact retries add no growth; overlapping batches contribute their
own compressed bytes but only newly retained ledger identities and XDR bytes.
Failed transactions produce no entry. A new history on an already populated
archive starts with a baseline per reset, observed at initialization; earlier
individual import times cannot be reconstructed. Reinitialization and derived
projection rebuilds do not rewrite the history. Keep the database in normal
backup and restore procedures.

This records logical retained bytes, not physical PostgreSQL disk usage, WAL,
object-store replicas, or billed storage. It complements rather than replaces
the private bulk and queued import-attempt histories. Entry timestamps are
observations within transactions, not an authoritative global commit clock.
