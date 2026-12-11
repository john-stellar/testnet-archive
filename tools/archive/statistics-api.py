#!/usr/bin/env python3
"""Read-only HTTP statistics for imported Stellar Testnet archive records."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
from datetime import timezone
from tools.public.http import PublicHTTPHandler, PublicHTTPServer
from public_security_headers import PublicSecurityHeaders
from public_cors import PublicCors, public_route
import json
from urllib.parse import urlsplit

from database_pool import connect_public
from archive_statistics import FIELDS, read_archive_statistics

SUMMARY_ROUTE = "/api/v1/statistics"
RESETS_ROUTE = "/api/v1/statistics/resets"
SCHEMA = "stellar-testnet-archive-statistics-v1"
MAX_SAFE_INTEGER = 2**53 - 1


def _safe_counts(rows):
    """Never emit integers that JavaScript JSON consumers cannot represent exactly."""
    for row in rows:
        if any(type(row[field]) is not int or
               not 0 <= row[field] <= MAX_SAFE_INTEGER for field in FIELDS):
            raise ValueError("Archive statistic exceeds public JSON safe integer range")
    return rows


def statistics(connection, route):
    """Return a consistent committed snapshot without upstream or XDR reads."""
    if route not in (SUMMARY_ROUTE, RESETS_ROUTE):
        raise ValueError("Unknown statistics endpoint")
    connection.execute("BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    try:
        as_of, *counts = connection.execute("""
            SELECT statement_timestamp(), coalesce(sum(ledger_count), 0),
                   coalesce(sum(transaction_count), 0),
                   coalesce(sum(operation_count), 0),
                   coalesce(sum(contract_event_count), 0)
            FROM ingested_archive_statistics
        """).fetchone()
        totals = dict(zip(("ledgers", "transactions", "operations", "contract_events"),
                          map(int, counts)))
        if any(not 0 <= value <= MAX_SAFE_INTEGER for value in totals.values()):
            raise ValueError("Archive total exceeds public JSON safe integer range")
        rows = _safe_counts(read_archive_statistics(connection))
        report = {"schema": SCHEMA, "as_of": as_of.astimezone(timezone.utc).isoformat()}
        if route == SUMMARY_ROUTE:
            return {**report, "totals": totals, "reset_count": len(rows)}
        return {**report, "resets": rows}
    finally:
        connection.rollback()


def handler(dsn):
    class StatisticsHandler(PublicCors, PublicSecurityHeaders, PublicHTTPHandler):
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

        def cors_route(self):
            return public_route(self.path, exact=(SUMMARY_ROUTE, RESETS_ROUTE))

        def do_GET(self):
            url = urlsplit(self.path)
            if url.scheme or url.netloc or url.path not in (SUMMARY_ROUTE, RESETS_ROUTE):
                self.respond(404, {"error": "Unknown endpoint"})
                return
            if url.query or url.fragment:
                self.respond(400, {"error": "Statistics endpoints accept no parameters"})
                return
            try:
                with connect_public(dsn, connect_timeout=5) as connection:
                    payload = statistics(connection, url.path)
            except Exception as error:
                # Never expose credentials, filesystem paths, or SQL error details.
                if not isinstance(error, (ValueError, OSError)):
                    import psycopg
                    if not isinstance(error, psycopg.Error):
                        raise
                self.respond(503, {"error": "Archive statistics unavailable"})
                return
            self.respond(200, payload)

        do_HEAD = do_GET

        def reject_write(self):
            self.respond(405, {"error": "Read-only endpoint"})

        do_POST = do_PUT = do_PATCH = do_DELETE = reject_write

    return StatisticsHandler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8081)
    args = parser.parse_args()
    # Database credentials come from the process's standard PostgreSQL
    # connection environment, never from public requests.
    with PublicHTTPServer((args.host, args.port), handler("")) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
