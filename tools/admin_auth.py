"""Server-side authentication for the separate administrator WSGI application."""

import hashlib
import hmac
import json
import os
import re
import sqlite3

if __package__:
    from .import_budget import ImportBudget
    from .import_jobs import FAILED_BATCH_ROUTE, JOBS_ENV, JOBS_ROUTE, JobStore, jobs_request
    from .import_history import HISTORY_ENV, HISTORY_ROUTE, QUEUE_HISTORY_ROUTE, search_history
    from .admin_audit import AUDIT_ENV, AuditLog
    from .admin_imports import imports_dashboard
    from .import_batch_selection import ROUTE as BATCH_ROUTE, batches_dashboard
    from .import_time_range import time_range_page, TIME_ROUTE
    from .import_boundary_preview import ROUTE as PREVIEW_ROUTE, boundary_preview_page
    from .import_object_resolution import resolve_request, RESOLVE_ROUTE, ImportLimits
    from .authorization import require_administrator
    from .csrf import ORIGIN_ENV, protect_csrf
else:
    from import_budget import ImportBudget
    from import_jobs import FAILED_BATCH_ROUTE, JOBS_ENV, JOBS_ROUTE, JobStore, jobs_request
    from import_history import HISTORY_ENV, HISTORY_ROUTE, QUEUE_HISTORY_ROUTE, search_history
    from admin_audit import AUDIT_ENV, AuditLog
    from admin_imports import imports_dashboard
    from import_batch_selection import ROUTE as BATCH_ROUTE, batches_dashboard
    from import_time_range import time_range_page, TIME_ROUTE
    from import_boundary_preview import ROUTE as PREVIEW_ROUTE, boundary_preview_page
    from import_object_resolution import resolve_request, RESOLVE_ROUTE, ImportLimits
    from authorization import require_administrator
    from csrf import ORIGIN_ENV, protect_csrf


DIGEST_ENV = "TESTNET_ARCHIVE_ADMIN_TOKEN_SHA256"
ACCOUNTS_ENV = "ARCHIVE_ADMIN_ACCOUNTS"
_HEX = re.compile(r"[0-9a-f]{64}")
_BEARER = re.compile(r"(?i:Bearer) ([0-9a-f]{64})")


def _json_response(start_response, status, payload, extra=()):
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    start_response(status, [
        ("Content-Type", "application/json; charset=utf-8"),
        ("Content-Length", str(len(body))),
        ("Cache-Control", "no-store"),
        ("X-Content-Type-Options", "nosniff"),
        *extra,
    ])
    return [body]


def protect_admin(application, token_sha256, *, audit, trusted_origin=None, allow_time_query=False):
    """Authenticate every request before calling an administrator-only app.

    Configuration is a lowercase SHA-256 digest of a randomly generated
    256-bit hexadecimal bearer credential, not a human password.
    Trust the WSGI server's scheme, never a client-supplied forwarding header.
    """
    if not isinstance(token_sha256, str) or not _HEX.fullmatch(token_sha256):
        raise ValueError("Administrator token digest must be 64 lowercase hex characters")
    expected = bytes.fromhex(token_sha256)
    guarded = protect_csrf(application, trusted_origin, allow_verified_bearer=True)

    def authenticated(environ, start_response):
        request = audit.request(environ)

        def deny(status, reason, payload, extra=()):
            audit.record(request, "denied", status=int(status[:3]), reason=reason)
            return _json_response(start_response, status, payload, extra)

        if environ.get("wsgi.url_scheme") != "https":
            return deny("403 Forbidden", "https_required", {"error": "HTTPS required"})
        # Never accept credentials from cookies, query strings, or form bodies.
        if environ.get("QUERY_STRING") and not (
            allow_time_query and environ.get("PATH_INFO") in {TIME_ROUTE, RESOLVE_ROUTE, HISTORY_ROUTE, QUEUE_HISTORY_ROUTE, FAILED_BATCH_ROUTE}
            and environ.get("REQUEST_METHOD") == "GET"
        ):
            return deny("400 Bad Request", "query_not_supported", {"error": "Query not supported"})
        header = environ.get("HTTP_AUTHORIZATION", "")
        match = _BEARER.fullmatch(header) if isinstance(header, str) else None
        if match is None or not hmac.compare_digest(
            hashlib.sha256(match[1].encode("ascii")).digest(), expected
        ):
            return deny("401 Unauthorized", "authentication_failed",
                                  {"error": "Administrator authentication required"},
                                  [("WWW-Authenticate", 'Bearer realm="archive-admin"')])

        # Do not expose the credential to downstream handlers. Replace any
        # asserted identity rather than trusting input from a proxy or client.
        trusted = dict(environ)
        trusted.pop("HTTP_AUTHORIZATION", None)
        trusted["REMOTE_USER"] = "administrator"
        trusted["AUTH_TYPE"] = "Bearer"
        principal = trusted["REMOTE_USER"]
        # Commit the authorization observation before privileged dispatch.
        # A failed audit write must not silently permit an administrative action.
        audit.record(request, "authenticated", principal=principal)

        def no_store(status, headers, exc_info=None):
            headers = [(name, value) for name, value in headers
                       if name.lower() != "cache-control"]
            headers.append(("Cache-Control", "no-store"))
            audit.record(request, "response", principal=principal, status=int(status[:3]))
            return start_response(status, headers, exc_info)

        def record_error():
            try:
                audit.record(request, "error", principal=principal, reason="handler_failed")
            except (OSError, sqlite3.Error):
                # The pre-dispatch event survives; preserve the original failure.
                pass

        try:
            result = guarded(trusted, no_store)
        except Exception:
            record_error()
            raise

        def stream():
            try:
                yield from result
            except Exception:
                record_error()
                raise
            finally:
                if hasattr(result, "close"):
                    try:
                        result.close()
                    except Exception:
                        record_error()
                        raise

        return stream()

    return authenticated


def _admin_routes(environ, start_response):
    if environ.get("PATH_INFO") != "/admin/whoami":
        return _json_response(start_response, "404 Not Found", {"error": "Not found"})
    if environ.get("REQUEST_METHOD") != "GET":
        return _json_response(start_response, "405 Method Not Allowed",
                              {"error": "Method not allowed"}, [("Allow", "GET")])
    return _json_response(start_response, "200 OK",
                          {"authenticated": True, "principal": environ["REMOTE_USER"]})


IMPORT_ROUTE = "/admin/imports"


def create_app(environ=None, *, import_application=None):
    """Authenticate and authorize every administrator request before import dispatch."""
    settings = os.environ if environ is None else environ
    if import_application is not None and not callable(import_application):
        raise TypeError("Import application must be callable")
    import_limits = ImportLimits.from_settings(settings)
    budget = ImportBudget.from_settings(settings)

    def resolve_selection(query):
        status, result = resolve_request(query,
            settings.get("TESTNET_ARCHIVE_SOURCE_INVENTORY_DATABASE"),
            settings.get("TESTNET_ARCHIVE_RETAINED_OBJECT_CATALOG"), limits=import_limits)
        return budget.apply(result) if status == "200 OK" else (status, result)

    def routes(request, start_response):
        path = request.get("PATH_INFO", "")
        if import_application is not None and (
            path == IMPORT_ROUTE or path.startswith(IMPORT_ROUTE + "/")
        ):
            return import_application(request, start_response)
        if settings.get(JOBS_ENV) and (path == JOBS_ROUTE or path.startswith(JOBS_ROUTE + "/")):
            return jobs_request(request,
                lambda status, payload, extra=(): _json_response(start_response, status, payload, extra),
                settings[JOBS_ENV], resolve_selection)
        if path in {HISTORY_ROUTE, QUEUE_HISTORY_ROUTE, FAILED_BATCH_ROUTE}:
            if request.get("REQUEST_METHOD") != "GET":
                return _json_response(start_response, "405 Method Not Allowed",
                                      {"error": "Method not allowed"}, [("Allow", "GET")])
            query = request.get("QUERY_STRING", "")
            try:
                if path in {QUEUE_HISTORY_ROUTE, FAILED_BATCH_ROUTE}:
                    database = settings.get(JOBS_ENV)
                    if not database:
                        raise OSError("Job store not configured")
                    store = JobStore(database)
                    result = (store.failed_batches(query) if path == FAILED_BATCH_ROUTE
                              else store.history(query))
                else:
                    result = search_history(settings.get(HISTORY_ENV), query)
            except (OSError, sqlite3.Error):
                return _json_response(start_response, "503 Service Unavailable",
                                      {"error": "Import history unavailable"})
            except ValueError:
                return _json_response(start_response, "400 Bad Request",
                                      {"error": "Invalid history query or configuration"})
            return _json_response(start_response, "200 OK", result)
        if path == RESOLVE_ROUTE:
            if request.get("REQUEST_METHOD") != "GET":
                return _json_response(start_response, "405 Method Not Allowed",
                                      {"error": "Method not allowed"}, [("Allow", "GET")])
            status, result = resolve_selection(request.get("QUERY_STRING", ""))
            return _json_response(start_response, status, result)
        if path == PREVIEW_ROUTE or path.startswith(PREVIEW_ROUTE + "/"):
            return boundary_preview_page(request, start_response,
                                         settings.get("TESTNET_ARCHIVE_SOURCE_INVENTORY_DATABASE"))
        if path == TIME_ROUTE:
            if request.get("REQUEST_METHOD") != "GET":
                return _json_response(start_response, "405 Method Not Allowed",
                                      {"error": "Method not allowed"}, [("Allow", "GET")])
            return time_range_page(request, start_response,
                                   settings.get("TESTNET_ARCHIVE_SOURCE_INVENTORY_DATABASE"),
                                   settings.get("TESTNET_ARCHIVE_IMPORT_TIMESTAMPS"))
        if path == BATCH_ROUTE or path.startswith(BATCH_ROUTE + "/"):
            return batches_dashboard(request, start_response,
                                     settings.get("TESTNET_ARCHIVE_SOURCE_INVENTORY_DATABASE"))
        if path == IMPORT_ROUTE:
            if request.get("REQUEST_METHOD") != "GET":
                return _json_response(start_response, "405 Method Not Allowed",
                                      {"error": "Method not allowed"}, [("Allow", "GET")])
            return imports_dashboard(
                start_response, settings.get("TESTNET_ARCHIVE_SOURCE_INVENTORY_DATABASE"),
                settings.get("TESTNET_ARCHIVE_IMPORTED_COVERAGE_SNAPSHOT"),
                settings.get("TESTNET_ARCHIVE_IMPORT_PROGRESS"), settings.get(JOBS_ENV),
            )
        return _admin_routes(request, start_response)

    authorized_routes = require_administrator(routes, settings.get(ACCOUNTS_ENV))
    protected = protect_admin(authorized_routes, settings.get(DIGEST_ENV),
                              audit=AuditLog(settings.get(AUDIT_ENV)),
                              trusted_origin=settings.get(ORIGIN_ENV),
                              allow_time_query=import_application is None)

    def administrator_only(request, start_response):
        # A misrouted public request must not enter the privileged middleware,
        # even if it carries a valid administrator credential.
        path = request.get("PATH_INFO", "")
        if path != "/admin" and not path.startswith("/admin/"):
            return _json_response(start_response, "404 Not Found", {"error": "Not found"})
        return protected(request, start_response)

    return administrator_only
