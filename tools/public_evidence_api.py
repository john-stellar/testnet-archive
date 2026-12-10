"""Read-only PostgreSQL provenance and verification observations for public API v1.

The results describe stored evidence and verifier claims. They do not independently
authenticate original bytes, consensus, or the completeness of historical coverage.
"""
from contextlib import closing
from database_pool import connect_public
from datetime import date, datetime, timezone
import base64
import binascii
import json
import re
from urllib.parse import urlsplit
from public_query import parse_query

from testnet_backref import validate_reset_date

PROVENANCE_ROUTE = "/api/v1/provenance"
VERIFICATIONS_ROUTE = "/api/v1/verifications"
SCHEMA = "stellar-testnet-public-evidence-v1"
SCOPE = (
    "Recorded archival object provenance and verifier observations only; "
    "passing checks do not establish consensus authenticity or independent "
    "checkpoint anchoring. Missing observations mean unknown, not failed."
)
DIGEST = re.compile(r"[a-f0-9]{64}\Z")
KINDS = {"byte_integrity", "ledger_sequences", "ledger_header_hashes"}


def parameters(query):
    values = parse_query(query, keep_blank_values=True, strict_parsing=True,
                      max_num_fields=6, errors="strict") if query else {}
    if any(key not in {"reset", "artifact_sha256", "check_kind", "outcome", "limit", "cursor"}
           or len(value) != 1 for key, value in values.items()):
        raise ValueError("unknown or repeated parameter")
    values = {key: item[0] for key, item in values.items()}
    if "reset" in values:
        validate_reset_date(values["reset"])
    if "artifact_sha256" in values and not DIGEST.fullmatch(values["artifact_sha256"]):
        raise ValueError("invalid artifact digest")
    if "check_kind" in values and values["check_kind"] not in KINDS:
        raise ValueError("invalid verification method")
    if "outcome" in values and values["outcome"] not in {"passed", "failed", "unavailable"}:
        raise ValueError("invalid verification outcome")
    if not re.fullmatch(r"[0-9]{1,4}", values.get("limit", "100")):
        raise ValueError("invalid limit")
    limit = int(values.get("limit", "100"))
    if not 1 <= limit <= 500:
        raise ValueError("limit out of range")
    cursor = None
    if "cursor" in values:
        token = values["cursor"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,2048}", token):
            raise ValueError("invalid cursor")
        try:
            decoded = base64.b64decode(
                token + "=" * (-len(token) % 4), altchars=b"-_", validate=True
            )
            data = json.loads(decoded)
        except (ValueError, UnicodeError, binascii.Error) as exc:
            raise ValueError("invalid cursor") from exc
        filters = {key: value for key, value in values.items()
                   if key not in {"cursor", "limit"}}
        if (not isinstance(data, list) or len(data) != 3
                or type(data[0]) is not int or data[0] != 1
                or data[1] != filters):
            raise ValueError("invalid cursor scope")
        cursor = data[2]
    return values, limit, cursor


def route(path):
    if path == PROVENANCE_ROUTE:
        return "provenance"
    if path == VERIFICATIONS_ROUTE:
        return "verifications"
    return None


def _timestamp(value):
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return value


def public_source_uri(value):
    """Withhold provenance URIs containing credentials, signatures, or fragments."""
    if not isinstance(value, str):
        return None
    try:
        parts = urlsplit(value)
        if (parts.scheme not in {"https", "s3"} or not parts.hostname
                or parts.username is not None or parts.password is not None
                or parts.query or parts.fragment):
            return None
        return value
    except ValueError:
        return None


def query_rows(connection, endpoint, values, limit, cursor):
    conditions, params = [], []
    if "reset" in values:
        conditions.append("o.reset_date = %s")
        params.append(values["reset"])
    if "artifact_sha256" in values:
        conditions.append("o.artifact_sha256 = %s")
        params.append(values["artifact_sha256"])
    if endpoint == "provenance":
        if "check_kind" in values or "outcome" in values:
            raise ValueError("verification filters do not apply to provenance")
        if cursor is not None:
            if not isinstance(cursor, str) or not DIGEST.fullmatch(cursor):
                raise ValueError("invalid provenance cursor")
            conditions.append("p.manifest_sha256 > %s")
            params.append(cursor)
        fields = (
            "p.manifest_sha256, p.archive_key, p.artifact_sha256, "
            "o.reset_date, o.relative_key, o.first_ledger, o.last_ledger, "
            "o.size_bytes, o.compression, o.network_id, "
            "p.source_uri, p.captured_at, p.manifest_schema, "
            "p.verification_scope, p.recorded_at"
        )
        statement = (
            "SELECT " + fields + " FROM archive_object_provenance p "
            "JOIN archival_objects o ON o.archive_key = p.archive_key "
            "AND o.artifact_sha256 = p.artifact_sha256 "
            + ("WHERE " + " AND ".join(conditions) + " " if conditions else "") +
            "ORDER BY p.manifest_sha256 LIMIT %s"
        )
        params.append(limit + 1)
    else:
        if "check_kind" in values:
            conditions.append("v.check_kind = %s")
            params.append(values["check_kind"])
        if "outcome" in values:
            conditions.append("v.outcome = %s")
            params.append(values["outcome"])
        if cursor is not None:
            if type(cursor) is not int or not 1 <= cursor <= 2**63 - 1:
                raise ValueError("invalid verification cursor")
            conditions.append("v.id > %s")
            params.append(cursor)
        statement = (
            "SELECT v.id, v.archive_key, v.artifact_sha256, o.reset_date, "
            "o.relative_key, o.first_ledger, o.last_ledger, v.check_kind, "
            "v.outcome, v.checked_at, v.verifier_version, "
            "EXISTS(SELECT 1 FROM archive_coverage_ranges c "
            "WHERE c.verification_id = v.id "
            "AND NOT EXISTS (SELECT 1 FROM archive_verification_results later "
            "WHERE later.archive_key = v.archive_key "
            "AND later.check_kind = v.check_kind "
            "AND (later.checked_at, later.id) > (v.checked_at, v.id))) "
            "AS current_coverage "
            "FROM archive_verification_results v "
            "JOIN archival_objects o ON o.archive_key = v.archive_key "
            "AND o.artifact_sha256 = v.artifact_sha256 "
            + ("WHERE " + " AND ".join(conditions) + " " if conditions else "") +
            "ORDER BY v.id LIMIT %s"
        )
        params.append(limit + 1)
    with connection.cursor() as cur:
        cur.execute(statement, params)
        names = [col.name for col in cur.description]
        return [dict(zip(names, row)) for row in cur.fetchall()]


def read_endpoint(dsn, path, query="", connect=None):
    endpoint = route(path)
    if endpoint is None:
        return 404, {"error": "Unknown endpoint"}
    values, limit, cursor = parameters(query)
    if not dsn and connect is None:
        return 503, {"error": "Evidence database is not configured"}
    session = (connect_public(dsn) if connect is None
               else closing(connect(dsn, connect_timeout=5)))
    with session as connection:
        connection.execute("BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        try:
            rows = query_rows(connection, endpoint, values, limit, cursor)
        finally:
            connection.rollback()
        page = rows[:limit]
        for item in page:
            for key, value in item.items():
                item[key] = (public_source_uri(value) if key == "source_uri"
                             else _timestamp(value))
        next_cursor = None
        if len(rows) > limit:
            last = page[-1]["id"] if endpoint == "verifications" else page[-1]["manifest_sha256"]
            filters = {key: value for key, value in values.items()
                       if key not in {"cursor", "limit"}}
            payload = json.dumps([1, filters, last], separators=(",", ":")).encode("utf-8")
            next_cursor = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
        return 200, {"schema": SCHEMA, "scope": SCOPE,
                     "observations": page, "next_cursor": next_cursor}
