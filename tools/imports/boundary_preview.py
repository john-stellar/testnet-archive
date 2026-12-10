"""Read-only preview of whole compressed batches intersecting a ledger selection."""

from contextlib import closing
from datetime import date
from html import escape
from pathlib import Path
import re
import sqlite3

ROUTE = "/admin/imports/boundary-preview"
SOURCE = "https://aws-public-blockchain.s3.amazonaws.com/v1.1/stellar/ledgers/testnet/"
MAX_INTERVALS = 1000


def parse_selection(path):
    match = re.fullmatch(re.escape(ROUTE) + r"/(\d{4}-\d{2}-\d{2})/([0-9]{1,10})/([0-9]{1,10})", path)
    if not match:
        raise ValueError("Invalid selection")
    reset, first, last = match.groups()
    first, last = int(first), int(last)
    if date.fromisoformat(reset).isoformat() != reset or not 2 <= first <= last <= 4294967295:
        raise ValueError("Invalid selection")
    return reset, first, last


def summarize_batches(rows, first, last):
    """Merge sorted overlapping or adjacent inclusive batch intervals."""
    covered = []
    count = 0
    for low, high in rows:
        count += 1
        if not 2 <= low <= high <= 4294967295 or low > last or high < first:
            raise ValueError("Invalid batch bounds")
        if covered and low <= covered[-1][1] + 1:
            covered[-1] = (covered[-1][0], max(high, covered[-1][1]))
        else:
            covered.append((low, high))
            if len(covered) > MAX_INTERVALS:
                raise ValueError("Too many disjoint intervals")
    extra, missing = [], []
    cursor = first
    for low, high in covered:
        if low < first:
            extra.append((low, first - 1))
        if high > last:
            extra.append((last + 1, high))
        if cursor < low:
            missing.append((cursor, low - 1))
        cursor = max(cursor, high + 1)
    if cursor <= last:
        missing.append((cursor, last))
    return count, covered, extra, missing


def preview(database, reset, first, last):
    uri = Path(database).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as connection:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        scan = connection.execute(
            "SELECT id, observed_at FROM source_scans WHERE source = ? ORDER BY id DESC LIMIT 1",
            (SOURCE,),
        ).fetchone()
        if scan is None:
            return None
        rows = connection.execute(
            """SELECT first_ledger, last_ledger FROM source_objects
               WHERE source = ? AND last_seen_scan = ? AND reset_date = ?
                 AND compression = 'zstd' AND first_ledger <= ? AND last_ledger >= ?
               ORDER BY first_ledger, last_ledger""",
            (SOURCE, scan[0], reset, last, first),
        )
        return scan, summarize_batches(rows, first, last)


def interval_text(intervals):
    return ", ".join(f"{low:,}–{high:,}" for low, high in intervals) or "None"


def boundary_preview_page(request, start_response, database):
    status, details = "200 OK", ""
    if request.get("REQUEST_METHOD") != "GET":
        status, details = "405 Method Not Allowed", "<p>Read-only preview.</p>"
    else:
        try:
            reset, first, last = parse_selection(request.get("PATH_INFO", ""))
        except ValueError:
            status, details = "400 Bad Request", "<p>Invalid ledger selection.</p>"
        else:
            details = f"<p>Reset {escape(reset)}; requested ledgers: {first:,}–{last:,} (inclusive).</p>"
            try:
                result = preview(database, reset, first, last) if database else None
                if result is None:
                    status = "503 Service Unavailable"
                    details += "<p>No completed source inventory is available.</p>"
                else:
                    (scan_id, observed), (count, covered, extra, missing) = result
                    details += (
                        f"<p>Completed source scan {scan_id:,}: {escape(observed)}</p>"
                        f"<p>{count:,} matching compressed batch(es).</p>"
                        "<dl>"
                        f"<dt>Whole-batch ledger coverage</dt><dd>{interval_text(covered)}</dd>"
                        f"<dt>Additional ledgers outside the requested range</dt><dd>{interval_text(extra)}</dd>"
                        f"<dt>Requested ledgers not covered by listed batches</dt><dd>{interval_text(missing)}</dd>"
                        "</dl>"
                    )
            except (OSError, sqlite3.Error, ValueError):
                status = "503 Service Unavailable"
                details += "<p>Preview unavailable; narrow the selection or refresh the source inventory.</p>"
    body = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>Batch-boundary preview · Stellar Testnet Archive</title></head><body>'
        '<main><p><a href="/admin/imports">Import dashboard</a></p>'
        '<h1>Batch-boundary expansion preview</h1>'
        '<p>Compressed source objects are selected whole. This preview is for one range, '
        'uses the latest completed inventory, and does not establish verified or imported '
        'coverage. Revalidate against the current inventory before importing. No import has started.</p>'
        + details + '</main></body></html>'
    ).encode("utf-8")
    headers = [
        ("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(body))),
        ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
        ("Referrer-Policy", "no-referrer"),
        ("Content-Security-Policy", "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"),
    ]
    if status.startswith("405"):
        headers.append(("Allow", "GET"))
    start_response(status, headers)
    return [body]
