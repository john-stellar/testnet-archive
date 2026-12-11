#!/usr/bin/env python3
"""Serve read-only, paginated public source-object observations from SQLite."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[1]))
import tools as _tools  # Configure grouped tool imports.

import argparse
from collections import OrderedDict
from contextlib import ExitStack
from tools.public.http import PublicHTTPHandler, PublicHTTPServer
from public_security_headers import PublicSecurityHeaders
from public_cors import PublicCors
from public_record_cache import record_cache_control
import json
import logging
import math
from pathlib import Path
import sqlite3
from threading import Lock
from time import monotonic
from urllib.parse import urlencode, urlsplit

import testnet_archive as archive
from public_query import (decode_token, encode_token, number, page_limit,
                          parameters as query_parameters, sort_order, validate_query_encoding)
from public_query_exports import (MAX_RESPONSE_BYTES, ResponseTooLarge, encode_json,
                                  export_response, split_export_query)
from public_archive_manifests import ROUTE as MANIFEST_ROUTE, serve_manifest
from public_api_errors import api_error, error_payload, error_response
import public_search as search
import public_record_pages as record_pages
from public_ledgers import read_endpoint as read_ledgers
from database_pool import connect_public, connect_public_sqlite, open_database_pool
from tools.public.environment import validate_public_api_environment
from public_account_activity import ROUTE as ACCOUNT_ROUTE, read_endpoint as account_endpoint
from public_transactions import ROUTE as TRANSACTIONS_ROUTE, read_endpoint as read_transactions
from public_reset_coverage import COVERAGE_ROUTE, RESETS_ROUTE, read_endpoint
from public_artifact_downloads import ROUTE as ARTIFACT_ROUTE, serve_artifact
from public_contract_events import ROUTE as EVENTS_ROUTE, read_endpoint as read_events
from public_contract_activity import ROUTE as CONTRACT_ROUTE, read_endpoint as contract_endpoint
from public_operations import ROUTE as OPERATIONS_ROUTE, read_endpoint as read_operation_endpoint
from public_evidence_api import (PROVENANCE_ROUTE, VERIFICATIONS_ROUTE,
                                 read_endpoint as read_evidence)

SOURCE = archive.BUCKET + "/" + archive.PREFIX
API_ROOT = "/api/v1"
ROUTE = API_ROOT + "/source-inventory"
API_VERSION = "v1"
LIVENESS_ROUTE = API_ROOT + "/health/live"
READINESS_ROUTE = API_ROOT + "/health/ready"
SCOPE = "Public listing observations only; not imported or verified."


def encode_cursor(scan, reset, status, row, sort="asc"):
    payload = [1, scan, reset, status, row["reset_date"], row["object_key"]]
    # Preserve existing ascending cursor tokens; descending tokens have a
    # distinct version and cannot be used in an ascending query.
    if sort == "desc":
        payload[0] = 2
    return encode_token(payload)


def decode_cursor(token, reset, status, sort="asc"):
    payload = decode_token(token)
    if (not isinstance(payload, list) or len(payload) != 6
            or type(payload[0]) is not int or payload[0] != (1 if sort == "asc" else 2)
            or type(payload[1]) is not int or not 1 <= payload[1] <= 2**63 - 1
            or payload[2:4] != [reset, status]
            or not isinstance(payload[4], str) or not isinstance(payload[5], str)):
        raise ValueError("invalid inventory cursor scope")
    _, scan, _, _, last_reset, key = payload
    archive.backref.validate_reset_date(last_reset)
    prefix = archive.PREFIX + last_reset + "/"
    if (reset is not None and last_reset != reset) or not key.startswith(prefix):
        raise ValueError("invalid inventory cursor position")
    canonical, _, _ = archive.object_key(last_reset, key[len(prefix):])
    if key != canonical:
        raise ValueError("invalid inventory cursor key")
    return scan, (last_reset, key)


def parameters(query):
    values = query_parameters(query, {"reset", "status", "limit", "offset",
                                      "scan_id", "cursor", "sort"})
    sort = sort_order(values.get("sort", "asc"))
    reset = values.get("reset")
    if reset is not None:
        archive.backref.validate_reset_date(reset)
    status = values.get("status", "all")
    if status not in {"all", "listed", "missing"}:
        raise ValueError("invalid status")
    limit = page_limit(values)
    offset = number(values.get("offset", "0"), 0, 2**63 - 1)
    scan = number(values["scan_id"], 1, 2**63 - 1) if "scan_id" in values else None
    if offset and scan is None:
        raise ValueError("scan_id required for subsequent pages")
    after = None
    if "cursor" in values:
        if "offset" in values:
            raise ValueError("cursor and offset are mutually exclusive")
        cursor_scan, after = decode_cursor(values["cursor"], reset, status, sort)
        if scan is not None and scan != cursor_scan:
            raise ValueError("scan_id does not match cursor")
        scan = cursor_scan
    return reset, status, limit, offset, scan, after, sort


def page_statement(reset, status, limit, offset, after, sort="asc"):
    direction = sort_order(sort).upper()
    operator = ">" if direction == "ASC" else "<"
    clauses, args = ["source = ?"], [SOURCE]
    if reset is not None:
        clauses.append("reset_date = ?")
        args.append(reset)
    if status != "all":
        clauses.append("listed_in_latest_scan = ?")
        args.append(int(status == "listed"))
    if after is not None:
        if reset is None:
            clauses.append(f"(reset_date, object_key) {operator} (?, ?)")
            args.extend(after)
        else:
            clauses.append(f"object_key {operator} ?")
            args.append(after[1])
    statement = (
        "SELECT reset_date, object_key, relative_key, first_ledger, last_ledger, "
        "size_bytes, compression, first_seen_at, last_seen_at, listed_in_latest_scan "
        "FROM source_object_status WHERE " + " AND ".join(clauses) +
        f" ORDER BY reset_date {direction}, object_key {direction} LIMIT ?"
    )
    args.append(limit + 1)
    # Retain legacy offset requests without using OFFSET on cursor requests.
    if offset:
        statement += " OFFSET ?"
        args.append(offset)
    return statement, args


def inventory(database, query):
    reset, status, limit, offset, expected, after, sort = parameters(query)
    uri = Path(database).resolve().as_uri() + "?mode=ro"
    with connect_public_sqlite(uri) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        # Pin the scan metadata and page to a single committed read transaction.
        connection.execute("BEGIN")
        scan = connection.execute(
            "SELECT id, observed_at FROM source_scans WHERE source = ? ORDER BY id DESC LIMIT 1",
            (SOURCE,),
        ).fetchone()
        if scan is None:
            return api_error("no_completed_inventory")
        if expected is not None and expected != scan["id"]:
            return api_error("inventory_changed")
        statement, args = page_statement(reset, status, limit, offset, after, sort)
        rows = connection.execute(statement, args).fetchall()
        items = [dict(row, listed_in_latest_scan=bool(row["listed_in_latest_scan"]))
                 for row in rows[:limit]]
        for item in items:
            # The API and website expose the same reset-qualified public identity,
            # independent of object-provider URLs and mutable scan identifiers.
            item["record_id"] = "downloads.html?" + urlencode([
                ("reset", item["reset_date"]), ("key", item["relative_key"])
            ])
        return 200, {
            "source": SOURCE, "scope": SCOPE, "scan_id": scan["id"],
            "observed_at": scan["observed_at"], "objects": items,
            "next_offset": offset + limit if after is None and len(rows) > limit else None,
            "next_cursor": encode_cursor(scan["id"], reset, status, items[-1], sort)
            if len(rows) > limit else None,
        }


def readiness(database):
    """Check the mandatory source catalog using the bounded public read path."""
    try:
        status, _ = inventory(database, "limit=1")
    except (OSError, sqlite3.Error):
        status = 503
    if status != 200:
        return api_error("catalog_unavailable")
    return 200, {"status": "ready"}


def discovery():
    return {"version": API_VERSION, "endpoints": {
        "source_inventory": ROUTE, "resets": RESETS_ROUTE, "coverage": COVERAGE_ROUTE,
        "provenance": PROVENANCE_ROUTE, "verifications": VERIFICATIONS_ROUTE,
        "contracts": CONTRACT_ROUTE, "operations": OPERATIONS_ROUTE,
        "contract_events": EVENTS_ROUTE, "transactions": TRANSACTIONS_ROUTE,
        "search": search.SEARCH_ROUTE, "artifact_downloads": ARTIFACT_ROUTE,
        "accounts": ACCOUNT_ROUTE, "manifests": MANIFEST_ROUTE,
        "liveness": LIVENESS_ROUTE, "readiness": READINESS_ROUTE,
    }}


def transaction_response(dsn, path, query):
    """Use an independent PostgreSQL read-only transaction per public request."""
    if dsn is None:
        return read_transactions(None, path, query)
    try:
        with connect_public(dsn) as connection:
            with connection.transaction():
                connection.execute("SET TRANSACTION READ ONLY")
                return read_transactions(connection, path, query)
    except (OSError, ImportError):
        return 503, {"error": "Imported transaction database unavailable"}
    except Exception as exc:
        # psycopg is an optional dependency for the existing SQLite service.
        if type(exc).__module__.startswith("psycopg"):
            return 503, {"error": "Imported transaction database unavailable"}
        raise


class PublicRateLimiter:
    """Bounded, thread-safe fixed windows keyed by the direct peer address."""

    def __init__(self, limit=120, window=60, max_clients=10000, clock=monotonic):
        if limit < 1 or window <= 0 or max_clients < 1:
            raise ValueError("Rate limit settings must be positive")
        self.limit = limit
        self.window = window
        self.max_clients = max_clients
        self.clock = clock
        self.clients = OrderedDict()
        self.lock = Lock()

    def retry_after(self, peer):
        """Consume a request; return zero on admission or retry seconds."""
        with self.lock:
            now = self.clock()
            while self.clients:
                first = next(iter(self.clients.values()))
                if first[0] > now:
                    break
                self.clients.popitem(last=False)
            if peer not in self.clients:
                if len(self.clients) >= self.max_clients:
                    return max(1, math.ceil(next(iter(self.clients.values()))[0] - now))
                self.clients[peer] = (now + self.window, 1)
                return 0
            expires, count = self.clients[peer]
            if count >= self.limit:
                return max(1, math.ceil(expires - now))
            self.clients[peer] = (expires, count + 1)
            return 0


def handler(database, resets_database=None, imported_snapshot=None, evidence_dsn=None, contract_dsn=None, operations_enabled=False, archive_dsn=None, search_pool=None, account_pool=None, *, publication_catalog=None, published_root=None, manifest_root=None, rate_limiter=None):
    if rate_limiter is None:
        rate_limiter = PublicRateLimiter()

    class InventoryHandler(PublicCors, PublicSecurityHeaders, PublicHTTPHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def respond(self, status, payload, path=None, export_format=None, retry_after=None):
            if status >= 400:
                error = payload.get("error")
                payload = error_payload(status, error.get("detail_code") if isinstance(error, dict) else None,
                                        error if isinstance(error, str) else None)
            content_type = "application/json; charset=utf-8"
            headers = {}
            try:
                if status == 200 and export_format is not None:
                    body, content_type, headers = export_response(
                        path, payload, export_format, max_bytes=MAX_RESPONSE_BYTES)
                else:
                    body = encode_json(payload, MAX_RESPONSE_BYTES)
            except ResponseTooLarge:
                # Reject before sending headers; never truncate an archive record
                # or advertise an unsuccessful export as an attachment.
                status, payload = api_error("response_too_large")
                body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
                content_type = "application/json; charset=utf-8"
                headers = {}
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            if status == 200 and path in (API_ROOT, API_ROOT + "/"):
                self.send_header("Link", '</records>; rel="alternate"; type="text/html"')
            immutable_record = (
                path is not None and export_format is None and (
                    (path.startswith(TRANSACTIONS_ROUTE + "/")
                     and isinstance(payload.get("transaction"), dict))
                    or (path.startswith(OPERATIONS_ROUTE + "/")
                        and isinstance(payload.get("operation"), dict)
                        and payload["operation"].get("result_xdr_base64") is not None)
                )
            )
            self.send_header("Cache-Control",
                             record_cache_control(status, self.command, immutable_record))
            self.send_header("X-Content-Type-Options", "nosniff")
            if retry_after is not None:
                self.send_header("Retry-After", str(retry_after))
            if status == 405:
                self.send_header("Allow", "GET, HEAD")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def respond_html(self, status, body):
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def public_url(self):
            # Reject targets outside the published public routes before dispatch.
            if not self.path.startswith("/") or self.path.startswith("//"):
                return None
            url = urlsplit(self.path)
            if url.scheme or url.netloc or url.fragment:
                return None
            exact = (API_ROOT, API_ROOT + "/", ROUTE, RESETS_ROUTE, COVERAGE_ROUTE,
                     PROVENANCE_ROUTE, VERIFICATIONS_ROUTE, EVENTS_ROUTE, TRANSACTIONS_ROUTE,
                     OPERATIONS_ROUTE, ARTIFACT_ROUTE, MANIFEST_ROUTE,
                     LIVENESS_ROUTE, READINESS_ROUTE)
            prefixes = (RESETS_ROUTE, COVERAGE_ROUTE, EVENTS_ROUTE, TRANSACTIONS_ROUTE,
                        OPERATIONS_ROUTE, CONTRACT_ROUTE, ACCOUNT_ROUTE)
            if (record_pages.is_route(url.path) or url.path in exact or url.path.startswith(tuple(route + "/" for route in prefixes))
                    or url.path == search.SEARCH_ROUTE
                    or url.path in {search.SEARCH_ROUTE + "/" + name for name in search.KINDS}):
                return url
            return None

        def admit(self):
            # Forwarded client identity is not trusted by this service.
            retry = rate_limiter.retry_after(self.client_address[0])
            if retry:
                self.respond(*api_error("rate_limited"), retry_after=retry)
                return False
            return True

        def cors_route(self):
            try:
                return self.public_url() is not None
            except (ValueError, UnicodeError):
                return False

        def admit_preflight(self):
            return self.admit()

        def do_GET(self):
            export_format = None
            path = None
            try:
                url = self.public_url()
                path = url.path if url is not None else None
                if url is not None:
                    if not self.admit():
                        return
                    validate_query_encoding(url.query)
                if url is None:
                    status, result = 404, {"error": "Unknown endpoint"}
                elif url.path in (LIVENESS_ROUTE, READINESS_ROUTE):
                    if url.query:
                        status, result = api_error("unexpected_query")
                    elif url.path == LIVENESS_ROUTE:
                        status, result = 200, {"status": "live"}
                    else:
                        status, result = readiness(database)
                elif record_pages.is_route(url.path):
                    readers = {
                        "ledgers": lambda path, query: read_ledgers(archive_dsn, path, query),
                        "transactions": lambda path, query: transaction_response(archive_dsn, path, query),
                        "operations": lambda path, query: (
                            read_operation_endpoint(path, query) if operations_enabled
                            else (503, {"error": "Public operation database is not configured"})
                        ),
                    }
                    self.respond_html(*record_pages.render(url.path, url.query, readers))
                    return
                elif url.path in (API_ROOT, API_ROOT + "/"):
                    status, result = (400, {"error": "Unexpected query"}) if url.query else (200, discovery())
                elif url.path == EVENTS_ROUTE or url.path.startswith(EVENTS_ROUTE + "/"):
                    status, result = read_events(archive_dsn, url.path, url.query)
                elif (url.path == TRANSACTIONS_ROUTE
                      or url.path.startswith(TRANSACTIONS_ROUTE + "/")):
                    status, result = transaction_response(archive_dsn, url.path, url.query)
                elif url.path == ARTIFACT_ROUTE:
                    serve_artifact(self, url.query, publication_catalog, published_root)
                    return
                elif url.path == MANIFEST_ROUTE:
                    serve_manifest(self, url.query, manifest_root)
                    return
                elif url.path == ROUTE:
                    query, export_format = split_export_query(url.query)
                    status, result = inventory(database, query)
                elif url.path in (PROVENANCE_ROUTE, VERIFICATIONS_ROUTE):
                    status, result = read_evidence(evidence_dsn, url.path, url.query)
                elif (url.path in (RESETS_ROUTE, COVERAGE_ROUTE)
                      or url.path.startswith((RESETS_ROUTE + "/", COVERAGE_ROUTE + "/"))):
                    query, export_format = split_export_query(url.query)
                    status, result = read_endpoint(
                        database, resets_database, imported_snapshot, url.path, query
                    )
                elif url.path.startswith(CONTRACT_ROUTE + "/"):
                    try:
                        status, result = contract_endpoint(contract_dsn, url.path, url.query)
                    except (ValueError, UnicodeError):
                        raise
                    except Exception:
                        # Never turn database failures into successful empty history.
                        status, result = 503, {"error": "Imported contract activity unavailable"}
                elif (url.path == OPERATIONS_ROUTE
                      or url.path.startswith(OPERATIONS_ROUTE + "/")):
                    status, result = (read_operation_endpoint(url.path, url.query)
                                      if operations_enabled else
                                      (503, {"error": "Public operation database is not configured"}))
                elif url.path.startswith(ACCOUNT_ROUTE + "/"):
                    try:
                        status, result = account_endpoint(account_pool, url.path, url.query)
                    except (ValueError, UnicodeError):
                        raise
                    except Exception:
                        status, result = 503, {"error": "Imported account activity unavailable"}
                elif (url.path == search.SEARCH_ROUTE or
                      url.path in {search.SEARCH_ROUTE + "/" + name for name in search.KINDS}):
                    if search_pool is None:
                        status, result = 503, {"error": "Public search database is not configured"}
                    else:
                        try:
                            with search_pool.connection() as connection:
                                connection.execute("SET TRANSACTION READ ONLY")
                                search.apply_search_budget(connection)
                                status, result = search.read_endpoint(connection, url.path, url.query)
                        except ValueError:
                            raise
                        except Exception:
                            self.log_error("Public search storage unavailable")
                            status, result = 503, {"error": "Public search database unavailable"}
                else:
                    status, result = 404, {"error": "Unknown endpoint"}
            except (ValueError, UnicodeError):
                status, result = 400, {"error": "Invalid public API query"}
            except (OSError, sqlite3.Error):
                status, result = 503, {"error": "Public catalog unavailable"}
            except Exception as error:
                if error.__class__.__module__.startswith(("psycopg", "psycopg_pool")):
                    status, result = 503, {"error": "Evidence database unavailable"}
                else:
                    logging.error("Unexpected public API failure")
                    status, result = api_error("internal_error")
            self.respond(status, result, path, export_format)

        do_HEAD = do_GET

        def reject_write(self):
            try:
                url = self.public_url()
            except (ValueError, UnicodeError):
                url = None
            if url is None:
                self.respond(*error_response(404, "Unknown endpoint"))
                return
            if self.admit():
                self.respond(*error_response(405, "Read-only endpoint"))

        do_POST = do_PUT = do_PATCH = do_DELETE = reject_write

        def send_error(self, code, message=None, explain=None):
            # Do not expose request-derived protocol error text.
            self.close_connection = True
            status = 405 if code == 501 else code
            self.respond(status, error_payload(status))

    return InventoryHandler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Existing persistent source-object catalog")
    parser.add_argument("--resets-database", type=Path,
                        help="Existing persistent reset discovery catalog")
    parser.add_argument("--imported-coverage", type=Path,
                        help="Trusted published imported-coverage JSON snapshot")
    parser.add_argument("--operations", action="store_true",
                        help="Enable PostgreSQL operation endpoints using private libpq runtime configuration")
    parser.add_argument("--archive-dsn", help="Existing read-only PostgreSQL archive DSN")
    parser.add_argument("--publication-catalog", type=Path,
                        help="Trusted publication allowlist of verified public artifacts")
    parser.add_argument("--published-root", type=Path,
                        help="Existing public artifact storage root (never private ingestion)")
    parser.add_argument("--manifest-root", type=Path,
                        help="Trusted public manifest publication directory")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--rate-limit", type=int, default=120,
                        help="Maximum public requests per peer per 60 seconds (default: 120)")
    args = parser.parse_args()
    if args.rate_limit < 1:
        parser.error("--rate-limit must be positive")
    # The optional public PostgreSQL connection is separate from source SQLite.
    # Configure it through the runtime environment, not a repository file.
    try:
        settings = validate_public_api_environment()
    except ValueError as exc:
        parser.error(str(exc))
    dsn = settings.public_dsn
    search_dsn = settings.search_dsn
    with ExitStack() as stack:
        account_pool = stack.enter_context(open_database_pool(dsn)) if dsn else None
        search_pool = stack.enter_context(open_database_pool(search_dsn)) if search_dsn else None
        with PublicHTTPServer(
            (args.host, args.port),
            handler(args.database, args.resets_database, args.imported_coverage,
                    evidence_dsn=settings.evidence_dsn,
                    contract_dsn=dsn, account_pool=account_pool,
                    operations_enabled=args.operations, archive_dsn=args.archive_dsn,
                    search_pool=search_pool, publication_catalog=args.publication_catalog,
                    published_root=args.published_root, manifest_root=args.manifest_root,
                    rate_limiter=PublicRateLimiter(limit=args.rate_limit)),
        ) as server:
            server.serve_forever()


if __name__ == "__main__":
    main()
