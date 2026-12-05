# Individual ledger range selection

On the protected administrator import dashboard, choose a discovered reset,
enter the first and last ledger sequences (inclusive), and select Add range.
Single-ledger selections are valid. Add additional ranges in the same or a
different reset, or remove ranges individually. The draft records each reset
date and both integer bounds, and rejects exact duplicates. Identical ledger
numbers in different resets remain distinct.

The controls use the latest completed source scan already displayed by the
dashboard. A selection must be within that reset's observed outer bounds and
the Stellar sequence domain (2–4294967295). These bounds can include gaps;
selection does not imply that all selected ledgers are listed or retrievable.
No inventory scan, network request, import job, or archive modification is
triggered. The JSON draft stays in memory and is lost on reload. Future
submission must revalidate every range against the server's current inventory,
deduplicate overlaps for planning, and enforce administrator authorization;
the draft is not an authorization or availability guarantee.

The dashboard permits only the exact locally shipped script using a CSP hash.
The static public explorer and its deployment are unchanged.

Each selected range links to a read-only batch-boundary expansion preview in a
new tab, preserving the in-memory draft. The preview uses the latest completed
source scan, selects intersecting compressed objects in that reset, and shows
whole-batch coverage, additional ledgers outside the request, and uncovered
requested intervals separately. It merges overlapping or adjacent intervals
without double-counting ledgers. The preview is per range, not a combined import
plan; inventory must be revalidated before any import. No import is started.
