"""Read-only, scan-pinned selection of individual compressed source objects."""

from base64 import b64encode
from contextlib import closing
from datetime import date
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re
import sqlite3

ROUTE = "/admin/imports/batches"
SOURCE = "https://aws-public-blockchain.s3.amazonaws.com/v1.1/stellar/ledgers/testnet/"
PAGE_SIZE = 100
SCRIPT = (Path(__file__).resolve().parents[1] / "imports/import-batch-selection.js").read_text(encoding="utf-8")
SCRIPT_CSP = "'sha256-" + b64encode(sha256(SCRIPT.encode("utf-8")).digest()).decode("ascii") + "'"


def route_parts(path):
    if path == ROUTE:
        return None
    match = re.fullmatch(re.escape(ROUTE) + r"/([1-9][0-9]{0,18})/(\d{4}-\d{2}-\d{2})/(0|[1-9][0-9]{0,18})", path)
    if not match:
        raise ValueError("Invalid batch page")
    scan, reset, offset = match.groups()
    if (date.fromisoformat(reset).isoformat() != reset or int(scan) > 2**63 - 1
            or int(offset) > 2**63 - 1 - PAGE_SIZE or int(offset) % PAGE_SIZE):
        raise ValueError("Invalid batch page")
    return int(scan), reset, int(offset)


def read_page(database, selection):
    """Read the latest complete scan and bounded page from one SQLite snapshot."""
    uri = Path(database).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as connection:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        scan = connection.execute(
            "SELECT id, observed_at FROM source_scans WHERE source = ? ORDER BY id DESC LIMIT 1",
            (SOURCE,),
        ).fetchone()
        if scan is None:
            return "503 Service Unavailable", None
        if selection is not None and selection[0] != scan[0]:
            return "409 Conflict", None
        resets = connection.execute(
            """SELECT reset_date, COUNT(*) FROM source_objects
               WHERE source = ? AND last_seen_scan = ? AND compression = 'zstd'
               GROUP BY reset_date ORDER BY reset_date DESC""", (SOURCE, scan[0]),
        ).fetchall()
        rows = []
        if selection is not None:
            _, reset, offset = selection
            rows = connection.execute(
                """SELECT object_key, relative_key, first_ledger, last_ledger, size_bytes
                   FROM source_objects WHERE source = ? AND last_seen_scan = ?
                   AND reset_date = ? AND compression = 'zstd'
                   ORDER BY first_ledger, last_ledger, object_key LIMIT ? OFFSET ?""",
                (SOURCE, scan[0], reset, PAGE_SIZE + 1, offset),
            ).fetchall()
            if not rows:
                return "404 Not Found", None
        return "200 OK", (scan, resets, rows)


def page_link(scan, reset, offset=0):
    return f"{ROUTE}/{scan}/{escape(reset, quote=True)}/{offset}"


def picker(scan, resets, rows, selection):
    scan_id, observed_at = scan
    links = []
    for reset, count in resets:
        try:
            if date.fromisoformat(reset).isoformat() != reset:
                continue
        except (TypeError, ValueError):
            continue
        links.append(f'<li><a href="{page_link(scan_id, reset)}">{escape(reset)}</a> '
                     f'({count:,} batches)</li>')
    result = (f'<p>Latest completed source scan: {escape(observed_at)}</p>'
              '<p>Choose a reset to browse its currently listed compressed batches.</p>'
              '<ul aria-label="Resets">' + "".join(links) + '</ul>')
    if not links:
        result += '<p>No selectable compressed source batches.</p>'
    if selection is not None:
        _, reset, offset = selection
        result += f'<h2>Source batches for {escape(reset)}</h2>'
        result += '<ul aria-label="Source batches">'
        for index, (key, relative, first, last, size) in enumerate(rows[:PAGE_SIZE]):
            item = escape(json.dumps({"reset_date": reset, "object_key": key,
                                      "relative_key": relative}, ensure_ascii=True), quote=True)
            result += (
                f'<li><label><input type="checkbox" data-batch="{item}" disabled> '
                f'{escape(relative)} — ledgers {first:,}–{last:,}; {size:,} compressed bytes'
                '</label></li>'
            )
        result += '</ul><nav aria-label="Batch pages">'
        if offset:
            result += f'<a href="{page_link(scan_id, reset, offset - PAGE_SIZE)}">Previous batches</a> '
        if len(rows) > PAGE_SIZE:
            result += f'<a href="{page_link(scan_id, reset, offset + PAGE_SIZE)}">Next batches</a>'
        result += '</nav>'
    return (result + f'<section id="batch-draft-root" data-scan="{scan_id}">'
            '<h2>Selected compressed batches</h2>'
            '<p>Selections are a tab-local draft, not an import job. They may be removed individually.</p>'
            '<p id="batch-status" role="status"></p>'
            '<ul id="batch-selected" aria-label="Selected source batches"></ul>'
            '<button id="batch-clear" type="button" disabled>Clear batch selection</button>'
            '<p><label for="batch-draft">Selected batches (JSON draft)</label> '
            '<textarea id="batch-draft" readonly rows="8" cols="48"></textarea></p>'
            '<noscript>JavaScript is required to edit this local draft.</noscript></section>'
            '<script type="text/javascript">' + SCRIPT + '</script>')


def batches_dashboard(environ, start_response, database):
    status = "200 OK"
    details = ""
    if environ.get("REQUEST_METHOD") != "GET":
        status, details = "405 Method Not Allowed", "<p>Read-only selection page.</p>"
    else:
        try:
            selection = route_parts(environ.get("PATH_INFO", ""))
            status, data = read_page(database, selection) if database else ("503 Service Unavailable", None)
            if data is not None:
                details = picker(*data, selection)
            elif status.startswith("409"):
                details = f'<p>Inventory changed. <a href="{ROUTE}">Restart batch selection</a> using the latest scan.</p>'
            elif status.startswith("404"):
                details = f'<p>No batches on this page. <a href="{ROUTE}">Choose a reset</a>.</p>'
            else:
                details = "<p>No completed source inventory is available.</p>"
        except ValueError:
            status, details = "400 Bad Request", "<p>Invalid batch page.</p>"
        except (OSError, sqlite3.Error):
            status, details = "503 Service Unavailable", "<p>Source inventory is temporarily unavailable.</p>"
    body = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>Compressed batch selection · Stellar Testnet Archive</title></head><body>'
        '<main><p><a href="/admin/imports">Import dashboard</a></p>'
        '<h1>Individual compressed source batches</h1>'
        '<p>Listed objects are observations, not proof of availability or verified archive coverage.</p>'
        + details + '</main></body></html>'
    ).encode("utf-8")
    headers = [
        ("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(body))),
        ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
        ("Referrer-Policy", "no-referrer"),
        ("Content-Security-Policy", "default-src 'none'; base-uri 'none'; form-action 'none'; "
         "frame-ancestors 'none'; script-src " + SCRIPT_CSP),
    ]
    if status.startswith("405"):
        headers.append(("Allow", "GET"))
    start_response(status, headers)
    return [body]
