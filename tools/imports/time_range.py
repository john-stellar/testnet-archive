"""Select source objects using observed ledger close-time bounds, never scan times."""

from contextlib import closing
from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import parse_qs

TIME_ROUTE = "/admin/imports/time-range"
SCHEMA = "stellar-testnet-import-timestamps-v1"
SOURCE = "https://aws-public-blockchain.s3.amazonaws.com/v1.1/stellar/ledgers/testnet/"
S3_PREFIX = "s3://aws-public-blockchain/"
KEY_PREFIX = "v1.1/stellar/ledgers/testnet/"
MAX_METADATA_BYTES = 16 * 1024 * 1024
MAX_RESULTS = 200
MAX_TIME = 253402300799
UTC_INPUT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2})?Z?")


def parse_range(query):
    if len(query) > 256:
        raise ValueError("query too long")
    params = parse_qs(query, strict_parsing=True, keep_blank_values=True, max_num_fields=2)
    if set(params) != {"start", "end"} or any(len(v) != 1 for v in params.values()):
        raise ValueError("expected start and end")
    values = []
    for field in ("start", "end"):
        value = params[field][0]
        if not UTC_INPUT.fullmatch(value):
            raise ValueError("expected UTC date and time")
        date = datetime.fromisoformat(value.removesuffix("Z")).replace(tzinfo=timezone.utc)
        seconds = int((date - datetime(1970, 1, 1, tzinfo=timezone.utc)).total_seconds())
        if not 0 <= seconds <= MAX_TIME:
            raise ValueError("unsupported UTC date")
        values.append(seconds)
    if values[0] > values[1]:
        raise ValueError("inverted range")
    return values[0], values[1], params["start"][0].removesuffix("Z"), params["end"][0].removesuffix("Z")


def catalog_rows(report):
    """Export only successfully decoded, source-bound Galexie batches."""
    if report["failed"]:
        raise ValueError("archive audit failed; refusing partial timestamp catalog")
    entries = []
    for row in report["results"]:
        source = row.get("source_uri", "")
        reset = row["reset_date"]
        prefix = S3_PREFIX + KEY_PREFIX + reset + "/"
        if not source.startswith(prefix):
            continue
        entries.append({
            "reset_date": reset, "object_key": source[len(S3_PREFIX):],
            "first_ledger": row["ledger_range"]["first"],
            "last_ledger": row["ledger_range"]["last"],
            "size_bytes": row["size_bytes"],
            "first_close_time": row["first_close_time"],
            "last_close_time": row["last_close_time"],
        })
    return {"schema": SCHEMA, "objects": entries}


def read_metadata(path):
    with Path(path).open("rb") as stream:
        raw = stream.read(MAX_METADATA_BYTES + 1)
    if len(raw) > MAX_METADATA_BYTES:
        raise ValueError("timestamp catalog exceeds size limit")
    report = json.loads(raw)
    if not isinstance(report, dict) or report.get("schema") != SCHEMA or not isinstance(report.get("objects"), list):
        raise ValueError("invalid timestamp catalog")
    indexed = {}
    for row in report["objects"]:
        if not isinstance(row, dict):
            raise ValueError("invalid timestamp row")
        reset, key = row.get("reset_date"), row.get("object_key")
        first, last, size, low, high = (row.get(field) for field in
            ("first_ledger", "last_ledger", "size_bytes", "first_close_time", "last_close_time"))
        if (not isinstance(reset, str) or not isinstance(key, str)
                or not key.startswith(KEY_PREFIX + reset + "/")
                or any(type(v) is not int for v in (first, last, size, low, high))
                or not 2 <= first <= last <= 4294967295 or size <= 0
                or not 0 <= low <= high <= MAX_TIME):
            raise ValueError("invalid timestamp row")
        identity = (reset, key, first, last, size)
        if identity in indexed:
            raise ValueError("duplicate timestamp row")
        indexed[identity] = (low, high)
    return indexed


def select_candidates(database, timestamps, start, end):
    """Match exact source identities and sizes in one completed inventory scan."""
    metadata = read_metadata(timestamps)
    uri = Path(database).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as connection:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        scan = connection.execute("SELECT id FROM source_scans WHERE source = ? ORDER BY id DESC LIMIT 1",
                                  (SOURCE,)).fetchone()
        if scan is None:
            return None
        matches, unknown, matched = [], 0, 0
        for row in connection.execute(
            """SELECT reset_date, object_key, first_ledger, last_ledger, size_bytes
               FROM source_objects WHERE source = ? AND last_seen_scan = ?
               ORDER BY reset_date, first_ledger, object_key""", (SOURCE, scan[0])
        ):
            bounds = metadata.get(row)
            if bounds is None:
                unknown += 1
            elif bounds[0] <= end and bounds[1] >= start:
                matched += 1
                if len(matches) < MAX_RESULTS:
                    matches.append((*row, *bounds))
        return matches, unknown, matched


def utc(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat().replace("+00:00", "Z")


def time_range_page(request, start_response, database, timestamps):
    status, message, results, start_value, end_value = "200 OK", "", "", "", ""
    query = request.get("QUERY_STRING", "")
    if query:
        try:
            start, end, start_value, end_value = parse_range(query)
        except (ValueError, OverflowError):
            status, message = "400 Bad Request", "Enter a valid inclusive UTC start and end."
        else:
            if not database or not timestamps:
                message = "Source inventory or ledger timestamp metadata is not configured."
            else:
                try:
                    selection = select_candidates(database, timestamps, start, end)
                except (OSError, ValueError, sqlite3.Error):
                    status, message = "503 Service Unavailable", "Source inventory or timestamp metadata is unavailable."
                else:
                    if selection is None:
                        message = "No completed source inventory scan."
                    else:
                        matches, unknown, matched = selection
                        message = f"{matched:,} matching candidate object(s); {unknown:,} object(s) excluded because timestamp metadata is unknown or no longer matches."
                        if matched > MAX_RESULTS:
                            message += f" Showing the first {MAX_RESULTS}; narrow the range to see the remaining candidates."
                        if matches:
                            rows = "".join(
                                f'<tr><th scope="row">{escape(reset)}</th><td>{escape(key)}</td>'
                                f"<td>{first:,} – {last:,}</td><td>{utc(low)} – {utc(high)}</td></tr>"
                                for reset, key, first, last, size, low, high in matches)
                            results = ('<table><caption>Selected candidate objects</caption><thead><tr>'
                                       '<th scope="col">Reset date</th><th scope="col">Source object</th>'
                                       '<th scope="col">Ledger range</th><th scope="col">Observed UTC bounds</th>'
                                       '</tr></thead><tbody>' + rows + '</tbody></table>')
    body = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>UTC import selection · Stellar Testnet Archive</title></head><body>'
        '<main><p><a href="/admin/imports">Import dashboard</a></p><h1>Select imports by UTC time range</h1>'
        '<p>Inclusive overlap with observed batch ledger close-time bounds selects whole candidate objects. '
        'This is approximate, not a claim of continuous coverage or exact ledger timestamps within the range. '
        'Scan, capture, and object modification times are not used. No import is started.</p>'
        f'<form method="get" action="{TIME_ROUTE}">'
        f'<p><label for="start">Start (UTC)</label> <input id="start" name="start" type="datetime-local" step="1" required value="{escape(start_value)}"></p>'
        f'<p><label for="end">End (UTC)</label> <input id="end" name="end" type="datetime-local" step="1" required value="{escape(end_value)}"></p>'
        '<button type="submit">Select candidate objects</button></form>'
        f'<p role="status">{escape(message)}</p>{results}</main></body></html>'
    ).encode("utf-8")
    start_response(status, [
        ("Content-Type", "text/html; charset=utf-8"),
        ("Content-Length", str(len(body))),
        ("X-Content-Type-Options", "nosniff"),
        ("Referrer-Policy", "no-referrer"),
        ("Content-Security-Policy", "default-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"),
    ])
    return [body]
