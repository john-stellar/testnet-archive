#!/usr/bin/env python3
"""Serve read-only contract activity references from a PostgreSQL archive."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
from tools.public.http import PublicHTTPHandler, PublicHTTPServer
from public_security_headers import PublicSecurityHeaders
from public_cors import PublicCors, public_route
import json
from urllib.parse import urlsplit

from public_contract_activity import ROUTE, read_endpoint


def handler(dsn):
    class ContractActivityHandler(PublicCors, PublicSecurityHeaders, PublicHTTPHandler):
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
            return public_route(self.path, prefixes=(ROUTE + "/",))

        def do_GET(self):
            try:
                url = urlsplit(self.path)
                if url.scheme or url.netloc or url.fragment:
                    status, payload = 404, {"error": "Unknown endpoint"}
                else:
                    status, payload = read_endpoint(dsn, url.path, url.query)
            except (ValueError, UnicodeError):
                status, payload = 400, {"error": "Invalid contract activity query"}
            except OSError:
                status, payload = 503, {"error": "Contract activity database unavailable"}
            except Exception as exc:
                # psycopg is an optional dependency for other archive tools.
                try:
                    import psycopg
                except ImportError:
                    raise exc
                if not isinstance(exc, psycopg.Error):
                    raise
                status, payload = 503, {"error": "Contract activity database unavailable"}
            self.respond(status, payload)

        do_HEAD = do_GET

        def reject_write(self):
            self.respond(405, {"error": "Read-only endpoint"})

        do_POST = do_PUT = do_PATCH = do_DELETE = reject_write

    return ContractActivityHandler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8083)
    args = parser.parse_args()
    # Uses libpq runtime configuration; no credentials are saved in files.
    with PublicHTTPServer((args.host, args.port), handler("")) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
