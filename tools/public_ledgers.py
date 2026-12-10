"""Read-only HTTP ledger listing and reset-qualified retrieval from PostgreSQL."""

import base64
import binascii
from datetime import date
import json
import re
from public_query import parse_query

from archive_pagination import Cursor, MAX_PAGE_SIZE, ledger_page
from database_pool import connect_public
from testnet_backref import MAX_LEDGER, validate_reset_date

ROUTE = "/api/v1/ledgers"
SCHEMA = "stellar-testnet-public-ledgers-v1"
SCOPE = ("Persisted reset-qualified ledger headers only; neither imported records "
         "nor their hashes independently establish canonical consensus authenticity.")
_CURSOR_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,512}\Z")
_NUMBER_PATTERN = re.compile(r"(?:0|[1-9][0-9]*)\Z")


def _number(raw, low, high):
    if not _NUMBER_PATTERN.fullmatch(raw) or len(raw) > 20:
        raise ValueError("Invalid ledger API number")
    value = int(raw)
    if not low <= value <= high:
        raise ValueError("Ledger API number out of range")
    return value


def _reset(raw):
    return date.fromisoformat(validate_reset_date(raw))


def encode_cursor(cursor):
    """Encode only fixed, JSON-compatible keyset state, never Python objects."""
    reset, _identity = cursor.scope[1:]
    last_date, sequence = cursor.position
    payload = [1, reset.isoformat() if reset else None,
               last_date.isoformat(), sequence]
    return base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode("ascii")
    ).decode("ascii").rstrip("=")


def decode_cursor(raw, reset):
    if not _CURSOR_PATTERN.fullmatch(raw):
        raise ValueError("Invalid ledger cursor")
    try:
        decoded = base64.b64decode(raw + "=" * (-len(raw) % 4),
                                   altchars=b"-_", validate=True)
        values = json.loads(decoded)
    except (ValueError, UnicodeError, binascii.Error) as exc:
        raise ValueError("Invalid ledger cursor") from exc
    if (not isinstance(values, list) or len(values) != 4
            or type(values[0]) is not int or values[0] != 1
            or values[1] != (reset.isoformat() if reset else None)
            or type(values[2]) is not str or type(values[3]) is not int):
        raise ValueError("Invalid ledger cursor scope")
    position_date = _reset(values[2])
    sequence = values[3]
    if not 1 <= sequence <= MAX_LEDGER or (reset and position_date != reset):
        raise ValueError("Invalid ledger cursor position")
    cursor = Cursor(("ledgers", reset, None), (position_date, sequence))
    if encode_cursor(cursor) != raw:
        raise ValueError("Noncanonical ledger cursor")
    return cursor


def parameters(path, query):
    """Return validated list parameters or exact reset/sequence identity."""
    if path == ROUTE:
        values = parse_query(query, keep_blank_values=True, strict_parsing=True,
                          max_num_fields=3, errors="strict") if query else {}
        if any(key not in {"reset", "limit", "cursor"} or len(v) != 1
               for key, v in values.items()):
            raise ValueError("Unknown or repeated ledger parameter")
        reset = _reset(values["reset"][0]) if "reset" in values else None
        limit = _number(values.get("limit", ["100"])[0], 1, MAX_PAGE_SIZE)
        cursor = decode_cursor(values["cursor"][0], reset) if "cursor" in values else None
        return reset, None, limit, cursor
    if not path.startswith(ROUTE + "/"):
        return None
    # Exact detail identity, never a sequence alone or a different reset.
    parts = path[len(ROUTE) + 1:].split("/")
    if len(parts) != 2 or query:
        raise ValueError("Invalid ledger detail path")
    return _reset(parts[0]), _number(parts[1], 1, MAX_LEDGER), None, None


def _metadata(row):
    reset, sequence, digest, close_time, version = row
    return {"reset_date": reset.isoformat(), "ledger_sequence": sequence,
            "ledger_hash": bytes(digest).hex(), "close_time": str(close_time),
            "ledger_version": version}


def read_endpoint(dsn, path, query="", *, connect=connect_public):
    """Return status and JSON payload without exposing database credentials."""
    values = parameters(path, query)
    if values is None:
        return 404, {"error": "Unknown endpoint"}
    reset, sequence, limit, cursor = values
    if dsn is None:
        return 503, {"error": "Ledger database is not configured"}
    # Each request uses its own read-only transaction; cursors do not pin snapshots.
    with connect(dsn) as connection:
        with connection.transaction():
            connection.execute("SET TRANSACTION READ ONLY")
            if sequence is None:
                page = ledger_page(connection, reset=reset, limit=limit, cursor=cursor)
                records = [_metadata(row) for row in page.rows]
                return 200, {
                    "schema": SCHEMA, "scope": SCOPE, "ledgers": records,
                    "next_cursor": encode_cursor(page.next_cursor)
                    if page.next_cursor else None,
                }
            row = connection.execute(
                "SELECT reset_date, ledger_sequence, ledger_hash, close_time, "
                "ledger_version, previous_ledger_hash, header_xdr "
                "FROM archive_ledger_headers "
                "WHERE reset_date = %s AND ledger_sequence = %s",
                (reset, sequence),
            ).fetchone()
            if row is None:
                return 404, {"error": "Ledger not present in imported headers",
                             "reset_date": reset.isoformat(),
                             "ledger_sequence": sequence}
            return 200, {
                "schema": SCHEMA, "scope": SCOPE,
                "ledger": {**_metadata(row[:5]),
                           "previous_ledger_hash": bytes(row[5]).hex(),
                           "header_xdr": base64.b64encode(bytes(row[6])).decode("ascii")},
            }
