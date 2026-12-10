# Streaming and bulk export format evaluation

Checklist 0339 — architectural decision; no new public endpoint or format is
enabled by this evaluation.

## Existing contracts

The [source inventory API](source/source-inventory-api.md) returns bounded JSON
pages with scan-pinned continuation tokens (up to 1,000 objects per page).
The [reset and coverage API](public/public-reset-coverage-api.md) distinguishes
source observations from imported coverage. The
[PostgreSQL keyset readers](cursor-pagination.md) are not hosted HTTP routes;
their cursors are positions, not immutable snapshot identifiers. Existing
[historical evidence packages](historical/historical-evidence-packages.md) preserve
original compressed XDR, exact manifest bytes, and verification reports.
The static explorer is not a bulk database service.

## Options and decision

| Format | Strengths | Trade-offs | Decision |
| --- | --- | --- | --- |
| Paginated JSON / CSV | Familiar clients, bounded requests, existing cursor semantics | Repeated requests; CSV cannot intrinsically distinguish null from empty strings or preserve nested types | Baseline for small query downloads; retain JSON as the canonical typed representation |
| NDJSON (optionally gzip) | One independent JSON object per line; incremental parsing; natural fit for nested metadata and exact decimal strings | No inherent schema, completion marker, or random access; proxies may buffer; a truncated stream may look valid | Preferred next streaming candidate; prototype with bounded requests and explicit completion semantics |
| JSON Text Sequences (RFC 7464) | Record separators support framing and recovery from malformed records | Less familiar client tooling; new framing contract | Defer unless multiline framing or recovery is a demonstrated requirement |
| Apache Parquet | Columnar compression, typed nullable columns, predicate and column pruning for analytical scans | Requires a stable schema and additional writer/reader dependencies; footer must be complete; unsuitable for an indefinite HTTP stream | Preferred next bulk analytics candidate; generate immutable files asynchronously outside request handlers |
| Arrow IPC stream | Typed record batches, efficient interchange with analytical clients | More specialized clients, schema evolution and memory management complexity | Defer until interactive analytical workloads justify the dependency |
| Original XDR + manifest / evidence ZIP | Exact archival bytes and reproducible evidence | Requires Stellar-aware decoders; not a general query result format | Keep independently available; never substitute derived exports for original evidence |

Do not add new dependencies, routes, media types, or compression contracts
yet. Start with NDJSON for incremental delivery and Parquet for offline
analytics if demand and measurement justify implementation. This ordering
is a design recommendation, not a claim of measured throughput or a promise
that these formats are currently supported.

## Synthetic size experiment

This standard-library experiment models 10,000 flat transaction-like
records with reset-qualified positions, a decimal string above JavaScript's
safe integer range, nullable text containing CSV-special characters, and a
boolean. It does not use archived or production data.

Run from a shell with Python 3:

```python
import csv
import gzip
import io
import json

rows = [
    dict(reset_date="2026-08-14", ledger_sequence=i + 2,
         transaction_index=i % 10, amount="9007199254740993",
         memo='comma, newline\n and "quote"' if i % 100 == 0 else None,
         success=i % 7 != 0)
    for i in range(10000)
]

def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"),
                      allow_nan=False)

array = compact(rows).encode()
ndjson = "".join(compact(row) + "\n" for row in rows).encode()
out = io.StringIO(newline="")
writer = csv.DictWriter(out, fieldnames=list(rows[0]))
writer.writeheader()
writer.writerows(rows)
data = out.getvalue().encode()

assert json.loads(array) == rows
assert [json.loads(line) for line in ndjson.splitlines()] == rows
assert len(list(csv.DictReader(io.StringIO(data.decode(), newline="")))) == len(rows)
for name, payload in [("JSON array", array), ("NDJSON", ndjson), ("CSV", data)]:
    print(name, len(payload), len(gzip.compress(payload, mtime=0)))
```

Observed size in bytes (gzip default compression, zero timestamp):

| Format | Uncompressed | gzip |
| --- | ---: | ---: |
| JSON array | 1,283,128 | 29,986 |
| NDJSON | 1,283,127 | 29,984 |
| CSV | 423,493 | 27,299 |

This unusually repetitive synthetic dataset favors compression; gzip byte
counts may vary with compressor versions. JSON and NDJSON round-trip the
typed data; the CSV assertion checks record framing only, not type fidelity.
The sample materializes rows for comparison and does not measure streaming
memory usage. No Parquet or Arrow size, latency, or throughput was measured.
Do not extrapolate to real nested Soroban metadata or XDR-heavy records.

## Shared requirements before release

- Use the same validated query filters, reset-qualified identity, stable
  total ordering, public field allowlist, and null/unknown semantics as the
  underlying query. Preserve exact integers and monetary values as decimal
  strings in JSON-derived formats; define explicit lossless Parquet types
  (or strings for values beyond their range). Keep raw XDR encoding explicit.
- Bound page sizes, record and response bytes, request duration, concurrency,
  and per-client work. Use a bounded fetch/encode loop with backpressure;
  cancel work and close database resources on disconnect. Do not hold a
  database transaction across multiple HTTP requests.
- For source inventory, pin the scan ID and reject a stale continuation.
  For imported data, use an immutable published snapshot or a bounded
  read-only consistent export job; do not misrepresent an ordinary keyset
  cursor as a snapshot. Keep scope, coverage limitations, and schema version
  with every export. Missing historical coverage is not a zero count.
- Define framing and completion before enabling NDJSON: a versioned metadata
  record, typed data records, and a terminal record with row count and
  continuation position; clients must reject absent or inconsistent terminal
  records. Errors before headers use the normal API error contract; failures
  after headers truncate the stream and must not masquerade as success.
  Choose a documented media type and negotiate compression independently.
- Generate bulk files in bounded background jobs, partition by reset and
  ledger range as appropriate, and publish atomically only after successful
  validation. Publish a versioned manifest with file sizes, SHA-256 digests,
  row counts, schema, query scope, snapshot identity, and coverage. Retain
  immutable object keys and support retry/range download of completed files;
  never expose internal paths, credentials, or private/admin records.
  Derived file digests establish byte integrity, not consensus authenticity.

## Validation gates

Before promoting either candidate, benchmark representative public-only
samples (flat ledgers, transactions with XDR references, nested contract
events, sparse or null fields) at several sizes. Compare total and compressed
bytes, first-byte latency, end-to-end throughput, peak process memory, DB
connection lifetime, client parsing compatibility, and concurrent-request
impact against paginated JSON and CSV. Record fixture scope, row count,
hardware, software versions, and compression settings. Set resource budgets
from measured results before enabling the feature.

Require automated round-trip tests for reset collisions, large signed and
unsigned values, decimal precision, nested values, Unicode, null versus
empty, ordering, and empty results. Exercise stale snapshots, interrupted
streams, cancellation, oversized rows, concurrent readers, and retry without
duplicates. For bulk files, verify schema, row counts, file digests, rejection
of incomplete files, and reproducibility from the same logical snapshot.
The current decision is documentation-only; existing API and ingestion tests
remain unchanged until an implementation changes behavior.
