#!/usr/bin/env python3
"""Read-only indexed asset activity for a single Stellar Testnet reset."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[1]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import base64
import binascii
from tools.public.http import PublicHTTPHandler, PublicHTTPServer
from public_security_headers import PublicSecurityHeaders
from public_cors import PublicCors, public_route
import json
import re
from urllib.parse import urlsplit

from public_query import parse_query

from database_pool import connect_public
import testnet_backref as backref

PREFIX = "/api/v1/assets/"
SCHEMA = "stellar-testnet-asset-activity-v1"
MAX_LEDGER = 2**32 - 1
HEX = re.compile(r"[a-f0-9]{64}\Z")
CODE = re.compile(r"[A-Za-z0-9]{1,12}\Z")
SCOPE = ("Derived asset references in retained Testnet imports; not proof of "
         "complete coverage, successful execution, balances, or trade volume.")


def asset_key(kind, parts):
    if kind == "native" and not parts:
        return "native"
    if kind == "credit" and len(parts) == 2:
        if CODE.fullmatch(parts[0]) and HEX.fullmatch(parts[1]):
            return "credit:" + ":".join(parts)
    if kind in ("pool", "contract") and len(parts) == 1 and HEX.fullmatch(parts[0]):
        return kind + ":" + parts[0]
    raise ValueError("Invalid asset identity")


def cursor_encode(reset, key, resource, position):
    payload = [1, reset, key, resource, *position]
    return base64.urlsafe_b64encode(json.dumps(
        payload, separators=(",", ":")).encode()).decode().rstrip("=")


def cursor_decode(token, reset, key, resource):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,1024}", token):
        raise ValueError("Invalid cursor")
    try:
        data = json.loads(base64.b64decode(
            token + "=" * (-len(token) % 4), altchars=b"-_", validate=True))
    except (ValueError, UnicodeError, binascii.Error) as exc:
        raise ValueError("Invalid cursor") from exc
    length = 5 if resource == "ledgers" else 6
    if (not isinstance(data, list) or len(data) != length
            or type(data[0]) is not int
            or data[:4] != [1, reset, key, resource]
            or any(type(x) is not int or not 0 <= x <= MAX_LEDGER
                   for x in data[4:]) or data[4] < 2):
        raise ValueError("Invalid cursor scope")
    return tuple(data[4:])


def parse_request(path, query):
    if not path.startswith(PREFIX):
        return None
    parts = path[len(PREFIX):].split("/")
    if len(parts) < 3 or any(not part for part in parts):
        raise ValueError("Invalid asset route")
    reset = backref.validate_reset_date(parts[0])
    resource = parts[-1]
    if resource not in ("ledgers", "transactions"):
        raise ValueError("Invalid resource")
    key = asset_key(parts[1], parts[2:-1])
    values = parse_query(query, keep_blank_values=True, strict_parsing=True,
                      max_num_fields=2) if query else {}
    if any(k not in ("limit", "cursor") or len(v) != 1 for k, v in values.items()):
        raise ValueError("Invalid parameters")
    raw = values.get("limit", ["100"])[0]
    if not re.fullmatch(r"[0-9]{1,4}", raw) or not 1 <= int(raw) <= 1000:
        raise ValueError("Invalid limit")
    token = values.get("cursor", [None])[0]
    after = cursor_decode(token, reset, key, resource) if token is not None else None
    return reset, key, resource, int(raw), after


def query_activity(connection, request):
    reset, key, resource, limit, after = request
    table = ("asset_ledger_activity" if resource == "ledgers"
             else "asset_transaction_activity")
    fields = ("ledger_sequence" if resource == "ledgers"
              else "ledger_sequence, transaction_index")
    order = ("ledger_sequence DESC" if resource == "ledgers"
             else "ledger_sequence DESC, transaction_index DESC")
    statement = (f"SELECT {fields} FROM {table} "
                 "WHERE reset_date = %s AND asset_key = %s")
    args = [reset, key]
    if after is not None:
        position = ("ledger_sequence" if resource == "ledgers"
                    else "(ledger_sequence, transaction_index)")
        placeholders = "%s" if resource == "ledgers" else "(%s, %s)"
        statement += f" AND {position} < {placeholders}"
        args.extend(after)
    statement += f" ORDER BY {order} LIMIT %s"
    args.append(limit + 1)
    connection.execute("BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    try:
        rows = connection.execute(statement, args).fetchall()
        items = []
        for row in rows[:limit]:
            if (type(row[0]) is not int or not 2 <= row[0] <= MAX_LEDGER
                    or (resource == "transactions" and (
                        type(row[1]) is not int or not 0 <= row[1] <= MAX_LEDGER))):
                raise ValueError("Invalid indexed position")
            item = {"reset_date": reset, "ledger_sequence": row[0]}
            if resource == "transactions":
                item["transaction_index"] = row[1]
            items.append(item)
        last = rows[limit - 1] if len(rows) > limit else None
        token = cursor_encode(reset, key, resource, tuple(last)) if last else None
        return {"schema": SCHEMA, "scope": SCOPE, "reset_date": reset,
                "asset_key": key, "resource": resource, "items": items,
                "next_cursor": token}
    finally:
        connection.rollback()


def handler(dsn=""):
    class Handler(PublicCors, PublicSecurityHeaders, PublicHTTPHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def respond(self, status, result):
            body = json.dumps(result, separators=(",", ":")).encode()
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
            return public_route(self.path, prefixes=(PREFIX,))

        def do_GET(self):
            url = urlsplit(self.path)
            if url.scheme or url.netloc or url.fragment:
                return self.respond(404, {"error": "Unknown endpoint"})
            try:
                request = parse_request(url.path, url.query)
                if request is None:
                    return self.respond(404, {"error": "Unknown endpoint"})
            except (ValueError, UnicodeError):
                return self.respond(400, {"error": "Invalid asset activity query"})
            try:
                with connect_public(dsn, connect_timeout=5) as conn:
                    response = query_activity(conn, request)
            except Exception as exc:
                if not isinstance(exc, (ValueError, OSError, ModuleNotFoundError)):
                    if not type(exc).__module__.startswith("psycopg"):
                        raise
                return self.respond(503, {"error": "Asset activity unavailable"})
            self.respond(200, response)

        do_HEAD = do_GET

        def reject_write(self):
            self.respond(405, {"error": "Read-only endpoint"})

        do_POST = do_PUT = do_PATCH = do_DELETE = reject_write

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8082)
    args = parser.parse_args()
    with PublicHTTPServer((args.host, args.port), handler()) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
