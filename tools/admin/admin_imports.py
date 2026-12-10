"""Read-only administrator import dashboard backed by completed source scans."""

from contextlib import closing
from html import escape
from pathlib import Path
import sqlite3

if __package__:
    from .import_range_selection import range_selector, SCRIPT_CSP
    from .import_progress import progress_section, queued_progress_section
    from .import_selection_coverage import source_ranges, range_status, STYLE, STYLE_CSP
else:
    from import_range_selection import range_selector, SCRIPT_CSP
    from import_progress import progress_section, queued_progress_section
    from import_selection_coverage import source_ranges, range_status, STYLE, STYLE_CSP

# Same source identifier as persist-source-objects.py; keep the WSGI module
# independent of the collector's script-only imports.
SOURCE = "https://aws-public-blockchain.s3.amazonaws.com/v1.1/stellar/ledgers/testnet/"


def inventory_summary(database):
    """Read the latest completed scan and its reset totals in one transaction."""
    uri = Path(database).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as connection:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        scan = connection.execute(
            "SELECT id, observed_at FROM source_scans WHERE source = ? "
            "ORDER BY id DESC LIMIT 1", (SOURCE,),
        ).fetchone()
        if scan is None:
            return None
        rows = connection.execute(
            """SELECT reset_date, COUNT(*), SUM(size_bytes),
                      MIN(first_ledger), MAX(last_ledger)
               FROM source_objects WHERE source = ? AND last_seen_scan = ?
               GROUP BY reset_date ORDER BY reset_date""",
            (SOURCE, scan[0]),
        ).fetchall()
        ranges = source_ranges(connection.execute(
            """SELECT reset_date, first_ledger, last_ledger
               FROM source_objects WHERE source = ? AND last_seen_scan = ?
               ORDER BY reset_date, first_ledger, last_ledger""",
            (SOURCE, scan[0]),
        ))
        return scan[1], rows, ranges


def imports_dashboard(start_response, database, imported_coverage=None, progress=None, jobs_database=None):
    """Render an authenticated page without executing or scheduling imports."""
    status = "200 OK"
    summary = None
    if not database:
        message = "Source inventory is not configured."
    else:
        try:
            summary = inventory_summary(database)
            message = "No completed source inventory scan."
        except (OSError, sqlite3.Error, ValueError):
            status = "503 Service Unavailable"
            message = "Source inventory is temporarily unavailable."

    if summary is not None:
        observed, rows, _ = summary
        message = f"Latest completed source scan: {observed}"
        if rows:
            table_rows = []
            for reset, count, size, first, last in rows:
                table_rows.append(
                    f'<tr><th scope="row">{escape(reset)}</th>'
                    f"<td>{count:,}</td><td>{size:,}</td>"
                    f"<td>{first:,} – {last:,}</td></tr>"
                )
            details = (
                f"<p>{len(rows):,} reset(s); {sum(row[1] for row in rows):,} listed objects.</p>"
                '<table><caption>Available source objects by reset</caption>'
                '<thead><tr><th scope="col">Reset date</th>'
                '<th scope="col">Listed objects</th>'
                '<th scope="col">Compressed bytes</th>'
                '<th scope="col">Observed ledger bounds</th></tr></thead>'
                "<tbody>" + "".join(table_rows) + "</tbody></table>"
            )
        else:
            details = "<p>No source objects were listed in this completed scan.</p>"
    else:
        details = "<p>Import candidates cannot be assessed without a completed source scan.</p>"

    body = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>Import dashboard · Stellar Testnet Archive</title>'
        '<style>' + STYLE + '</style></head><body>'
        '<main><h1>Import dashboard</h1>'
        '<p>Administrator workspace for historical Testnet imports.</p>'
        + progress_section(progress) + queued_progress_section(jobs_database) +
        '<section aria-labelledby="inventory-heading"><h2 id="inventory-heading">Source inventory</h2>'
        f'<p role="status">{escape(message)}</p>{details}'
        '<p>Listed objects and ledger bounds are upstream observations, not imported, '
        'verified, or contiguous ledger coverage.</p></section>'
        '<section aria-labelledby="selection-heading"><h2 id="selection-heading">Import selection</h2>'
        '<p><a href="/admin/imports/batches">Select individual compressed source batches</a></p>'
        + range_status(summary[2] if summary is not None else {}, imported_coverage)
        + range_selector(summary[1] if summary is not None else [])
        + '<p><a href="/admin/imports/time-range">Select candidates by approximate UTC time range</a></p>'
        + '<p>This dashboard does not modify the archive or start imports.</p></section>'
        + '<section><h2>Import job history</h2><p><a href="/admin/imports/history/queued">Queued job history (JSON)</a> · '
        + '<a href="/admin/imports/history">Bulk collector history (JSON)</a></p>'
        + '<p>Search by job ID or reset using q; filter by status and page using before.</p></section>'
        + '<section><h2>Failed batch queue</h2><p><a href="/admin/imports/failed-batches">Inspect failed batches (JSON)</a></p>'
        + '<p>Only the batch at each terminal failed job checkpoint is listed; later unattempted batches are excluded.</p></section>'
        '</main></body></html>'
    ).encode("utf-8")
    start_response(status, [
        ("Content-Type", "text/html; charset=utf-8"),
        ("Content-Length", str(len(body))),
        ("X-Content-Type-Options", "nosniff"),
        ("Referrer-Policy", "no-referrer"),
        ("Content-Security-Policy",
         "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; "
         "connect-src 'self'; script-src " + SCRIPT_CSP + "; style-src " + STYLE_CSP),
    ])
    return [body]
