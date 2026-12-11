#!/usr/bin/env python3
"""Serve read-only, reset-qualified PostgreSQL ledger metadata over HTTP."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
from tools.public.http import PublicHTTPHandler, PublicHTTPServer
from public_security_headers import PublicSecurityHeaders
from public_cors import PublicCors, public_route
from public_record_cache import record_cache_control
import json
from urllib.parse import urlsplit

from public_ledgers import ROUTE, read_endpoint


def handler(dsn):
    class LedgerHandler(PublicCors, PublicSecurityHeaders, PublicHTTPHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def respond(self, status, payload, *, immutable_record=False):
            body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control",
                             record_cache_control(status, self.command, immutable_record))
            self.send_header("X-Content-Type-Options", "nosniff")
            if status == 405:
                self.send_header("Allow", "GET, HEAD")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def cors_route(self):
            return public_route(self.path, exact=(ROUTE,), prefixes=(ROUTE + "/",))

        def do_GET(self):
            immutable_record = False
            try:
                url = urlsplit(self.path)
                if url.scheme or url.netloc:
                    status, payload = 404, {"error": "Unknown endpoint"}
                else:
                    status, payload = read_endpoint(dsn, url.path, url.query)
                    immutable_record = (url.path.startswith(ROUTE + "/")
                                        and not url.query and not url.fragment
                                        and isinstance(payload.get("ledger"), dict))
            except (ValueError, UnicodeError):
                status, payload = 400, {"error": "Invalid ledger API query"}
            except OSError:
                status, payload = 503, {"error": "Ledger database unavailable"}
            except Exception as exc:
                # psycopg is optional for other archive tooling.
                import psycopg
                if not isinstance(exc, psycopg.Error):
                    raise
                status, payload = 503, {"error": "Ledger database unavailable"}
            self.respond(status, payload, immutable_record=immutable_record)

        do_HEAD = do_GET

        def reject_write(self):
            self.respond(405, {"error": "Read-only endpoint"})

        do_POST = do_PUT = do_PATCH = do_DELETE = reject_write

    return LedgerHandler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8081)
    args = parser.parse_args()
    # libpq reads runtime connection configuration; no DSN is stored in files.
    with PublicHTTPServer((args.host, args.port), handler("")) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
