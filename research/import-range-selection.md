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
No new inventory scan, import job, or archive modification is triggered. The JSON draft stays in memory and is lost on reload. Future
submission must revalidate every range against the server's current inventory,
deduplicate overlaps for planning, and enforce administrator authorization;
the draft is not an authorization or availability guarantee.

The dashboard permits only the exact locally shipped script using a CSP hash.
The static public explorer and its deployment are unchanged.

## Automatic source object resolution

Adding or removing a ledger range automatically requests a read-only plan from
`GET /admin/imports/resolve?ranges=<URL-encoded JSON draft>`. The authenticated
endpoint reads one completed inventory snapshot, merges overlapping and adjacent
ranges within each reset, includes each intersecting source object once, and
reports exact uncovered intervals. Whole compressed objects are listed even if
only one ledger overlaps. Overlapping source batches are included conservatively;
this is not a minimum-size download optimization. Stale objects and other resets
are excluded. The plan includes the scan ID, normalized ranges, object keys,
ledger bounds, and compressed byte sizes. Empty or unavailable inventory is not
silently treated as a complete plan. Requests are limited to 100 ranges and 2,000
objects; narrow larger selections rather than using a partial plan.

The browser clears a prior plan while resolving and discards superseded responses.
It requires the same authenticated HTTPS access as the dashboard; the script never
stores or constructs a bearer credential. No import is started. Revalidate the
plan against the current source catalog at any future job submission boundary.

## Batch-boundary expansion preview

Each selected range links to a read-only batch-boundary expansion preview in a
new tab, preserving the in-memory draft. The preview uses the latest completed
source scan, selects intersecting compressed objects in that reset, and shows
whole-batch coverage, additional ledgers outside the request, and uncovered
requested intervals separately. It merges overlapping or adjacent intervals
without double-counting ledgers. The preview is per range, not a combined import
plan; inventory must be revalidated before any import. No import is started.
