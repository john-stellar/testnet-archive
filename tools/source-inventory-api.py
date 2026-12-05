#!/usr/bin/env python3
"""Serve read-only, paginated public source-object observations from SQLite."""

import argparse
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import parse_qs, urlsplit

import testnet_archive as archive

SOURCE = archive.BUCKET + "/" + archive.PREFIX
ROUTE = "/api/v1/source-inventory"
SCOPE = "Public listing observations only; not imported or verified."


def number(value, minimum, maximum):
    if not re.fullmatch(r"[0-9]{1,19}", value):
        raise ValueError("invalid numeric parameter")
    value = int(value)
    if not minimum <= value <= maximum:
        raise ValueError("numeric parameter out of range")
    return value


def parameters(query):
    values = parse_qs(query, keep_blank_values=True, strict_parsing=True,
                      max_num_fields=5, errors="strict") if query else {}
    if any(key not in {"reset", "status", "limit", "offset", "scan_id"}
           or len(value) != 1 for key, value in values.items()):
        raise ValueError("unknown or repeated parameter")
    values = {key: value[0] for key, value in values.items()}
    reset = values.get("reset")
    if reset is not None:
        archive.backref.validate_reset_date(reset)
    status = values.get("status", "all")
    if status not in {"all", "listed", "missing"}:
        raise ValueError("invalid status")
    limit = number(values.get("limit", "100"), 1, 1000)
    offset = number(values.get("offset", "0"), 0, 2**63 - 1)
    scan = number(values["scan_id"], 1, 2**63 - 1) if "scan_id" in values else None
    if offset and scan is None:
        raise ValueError("scan_id required for subsequent pages")
    return reset, status, limit, offset, scan


def inventory(database, query):
    reset, status, limit, offset, expected = parameters(query)
    uri = Path(database).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        # Pin the scan metadata and page to a single committed read transaction.
        connection.execute("BEGIN")
        scan = connection.execute(
            "SELECT id, observed_at FROM source_scans WHERE source = ? ORDER BY id DESC LIMIT 1",
            (SOURCE,),
        ).fetchone()
        if scan is None:
            return 503, {"error": "No completed source inventory"}
        if expected is not None and expected != scan["id"]:
            return 409, {"error": "Inventory changed; restart pagination"}
        clauses, args = ["source = ?"], [SOURCE]
        if reset is not None:
            clauses.append("reset_date = ?")
            args.append(reset)
        if status != "all":
            clauses.append("listed_in_latest_scan = ?")
            args.append(int(status == "listed"))
        where = " AND ".join(clauses)
        rows = connection.execute(
            "SELECT reset_date, object_key, relative_key, first_ledger, last_ledger, "
            "size_bytes, compression, first_seen_at, last_seen_at, listed_in_latest_scan "
            "FROM source_object_status WHERE " + where +
            " ORDER BY reset_date, object_key LIMIT ? OFFSET ?",
            (*args, limit + 1, offset),
        ).fetchall()
        items = [dict(row, listed_in_latest_scan=bool(row["listed_in_latest_scan"]))
                 for row in rows[:limit]]
        return 200, {
            "source": SOURCE, "scope": SCOPE, "scan_id": scan["id"],
            "observed_at": scan["observed_at"], "objects": items,
            "next_offset": offset + limit if len(rows) > limit else None,
        }


def handler(database):
    class InventoryHandler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def respond(self, status, payload):
            body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if status == 405:
                self.send_header("Allow", "GET, HEAD")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self):
            try:
                url = urlsplit(self.path)
                if url.path != ROUTE or url.scheme or url.netloc:
                    self.respond(404, {"error": "Unknown endpoint"})
                    return
                status, result = inventory(database, url.query)
            except (ValueError, UnicodeError):
                status, result = 400, {"error": "Invalid inventory query"}
            except (OSError, sqlite3.Error):
                status, result = 503, {"error": "Source inventory unavailable"}
            self.respond(status, result)

        do_HEAD = do_GET

        def reject_write(self):
            self.respond(405, {"error": "Read-only endpoint"})

        do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = reject_write

    return InventoryHandler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Existing persistent source-object catalog")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    with ThreadingHTTPServer((args.host, args.port), handler(args.database)) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
