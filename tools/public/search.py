"""Bounded, reset-qualified public search over persisted PostgreSQL indexes.

Search returns recorded ledger identities and typed references, not evidence of
consensus authenticity. It never consults live Testnet or locally uploaded files.
"""

import base64
import binascii
from datetime import date
import json
import re
from public_query import parse_query

SEARCH_ROUTE = "/api/v1/search"
KINDS = {"ledgers": "ledger", "transactions": "transaction",
         "accounts": "account", "contracts": "contract", "assets": "asset"}
SCOPE = ("Searches persisted Testnet archive records and derived references only; "
         "matches do not establish consensus authenticity or completeness.")
_MAX_LIMIT = 100
_MAX_QUERY_LENGTH = 4096
_SEARCH_TIMEOUT_MS = 2000
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_HEX = re.compile(r"[0-9a-fA-F]{64}")
_LEDGER = re.compile(r"(?:0|[1-9][0-9]{0,9})")
_ASSET = re.compile(
    r"native|credit:[A-Za-z0-9]{1,12}:[0-9a-f]{64}|(?:pool|contract):[0-9a-f]{64}"
)
_TOKEN = re.compile(r"[A-Za-z0-9_-]{1,1024}")


def _date(value):
    if not isinstance(value, str) or not _DATE.fullmatch(value):
        raise ValueError("Invalid reset date")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("Invalid reset date") from exc
    if parsed.isoformat() != value:
        raise ValueError("Invalid reset date")
    return parsed


def _strkey(value):
    if not re.fullmatch(r"[GCM][A-Z2-7]{55,68}", value):
        raise ValueError("Invalid Stellar address")
    if len(value) != (69 if value[0] == "M" else 56):
        raise ValueError("Invalid Stellar address")
    try:
        decoded = base64.b32decode(value + "=" * (-len(value) % 8), casefold=False)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Invalid Stellar address") from exc
    if (len(decoded) != (43 if value[0] == "M" else 35)
            or decoded[0] != {"G": 48, "M": 96, "C": 16}[value[0]]
            or base64.b32encode(decoded).decode("ascii").rstrip("=") != value
            or binascii.crc_hqx(decoded[:-2], 0).to_bytes(2, "little") != decoded[-2:]):
        raise ValueError("Invalid Stellar address")
    return ("account" if value[0] in "GM" else "contract", decoded[1:33],
            int.from_bytes(decoded[33:41], "big") if value[0] == "M" else None)


def _query(value):
    if not isinstance(value, str) or len(value) > 128:
        raise ValueError("Invalid search query")
    value = value.strip()
    if _LEDGER.fullmatch(value) and 2 <= int(value) <= 4294967295:
        return "ledger", str(int(value)), int(value), None
    if _HEX.fullmatch(value):
        return "transaction", value.lower(), bytes.fromhex(value), None
    if value.startswith(("G", "M", "C")):
        kind, identity, muxed = _strkey(value)
        return kind, value, identity, muxed
    if _ASSET.fullmatch(value):
        return "asset", value, value, None
    raise ValueError("Invalid search query")


def _cursor_encode(kind, query, reset, position):
    data = [1, kind, query, reset.isoformat() if reset else None,
            position[0].isoformat(), *position[1:]]
    return base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode()).decode().rstrip("=")


def _cursor_decode(value, kind, query, reset):
    if not _TOKEN.fullmatch(value):
        raise ValueError("Invalid search cursor")
    try:
        raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
        decoded = json.loads(raw)
    except (ValueError, UnicodeError, binascii.Error) as exc:
        raise ValueError("Invalid search cursor") from exc
    if (base64.urlsafe_b64encode(raw).decode().rstrip("=") != value
            or not isinstance(decoded, list)
            or len(decoded) != (6 if kind == "ledger" else 7)
            or type(decoded[0]) is not int or decoded[0] != 1
            or decoded[1:4] != [kind, query, reset.isoformat() if reset else None]):
        raise ValueError("Invalid or mismatched search cursor")
    position = (_date(decoded[4]), *decoded[5:])
    if (reset and position[0] != reset
            or any(type(x) is not int or not 0 <= x <= 4294967295 for x in position[1:])
            or position[1] < (2 if kind != "ledger" else 1)):
        raise ValueError("Invalid search cursor position")
    return position


def _parameters(path, query):
    if path == SEARCH_ROUTE:
        route_kind = None
    elif path.startswith(SEARCH_ROUTE + "/"):
        suffix = path[len(SEARCH_ROUTE) + 1:]
        if suffix not in KINDS:
            return None
        route_kind = KINDS[suffix]
    else:
        return None
    if len(query) > _MAX_QUERY_LENGTH:
        raise ValueError("Search parameters too large")
    values = parse_query(query, keep_blank_values=True, strict_parsing=True,
                      max_num_fields=4, errors="strict") if query else {}
    if (any(key not in {"q", "reset", "limit", "cursor"} or len(entries) != 1
            for key, entries in values.items()) or "q" not in values):
        raise ValueError("Invalid search parameters")
    kind, normalized, identity, muxed = _query(values["q"][0])
    if route_kind is not None and route_kind != kind:
        raise ValueError("Search query does not match endpoint")
    reset = _date(values["reset"][0]) if "reset" in values else None
    raw_limit = values.get("limit", ["25"])[0]
    if not re.fullmatch(r"[1-9][0-9]{0,2}", raw_limit) or int(raw_limit) > _MAX_LIMIT:
        raise ValueError("Invalid search limit")
    cursor = (_cursor_decode(values["cursor"][0], kind, normalized, reset)
              if "cursor" in values else None)
    return kind, normalized, identity, muxed, reset, int(raw_limit), cursor


def _statement(kind, identity, muxed, reset, after, limit):
    """All SQL table names and projections are internal constants, never user input."""
    if kind == "ledger":
        columns = ("reset_date", "ledger_sequence")
        query = ("SELECT reset_date, ledger_sequence, ledger_hash FROM archive_ledger_headers "
                 "WHERE ledger_sequence = %s")
        args = [identity]
    elif kind == "transaction":
        columns = ("reset_date", "ledger_sequence", "transaction_index")
        query = ("SELECT reset_date, ledger_sequence, transaction_index, transaction_hash "
                 "FROM transaction_envelopes JOIN transaction_results "
                 "USING (reset_date, ledger_sequence, transaction_index) "
                 "WHERE transaction_hash = %s")
        args = [identity]
    else:
        columns = ("reset_date", "ledger_sequence", "transaction_index")
        table = {"account": "account_transaction_activity",
                 "contract": "contract_transaction_activity",
                 "asset": "asset_transaction_activity"}[kind]
        field = {"account": "account_id", "contract": "contract_id",
                 "asset": "asset_key"}[kind]
        if kind == "account" and muxed is not None:
            table = "muxed_account_transaction_activity"
        query = ("SELECT reset_date, ledger_sequence, transaction_index FROM " + table +
                 " WHERE " + field + " = %s")
        args = [identity]
        if muxed is not None:
            query += " AND muxed_id = %s"
            args.append(muxed)
    if reset is not None:
        query += " AND reset_date = %s"
        args.append(reset)
    if after is not None:
        keys = columns if reset is None else columns[1:]
        values = after if reset is None else after[1:]
        query += " AND (" + ", ".join(keys) + ") < (" + ", ".join(["%s"] * len(keys)) + ")"
        args.extend(values)
    query += " ORDER BY " + ", ".join(column + " DESC" for column in columns)
    query += " LIMIT %s"
    args.append(limit + 1)
    return query, tuple(args)


def apply_search_budget(connection):
    """Cap search execution within the caller's transaction, never loosen its timeout."""
    connection.execute(
        "SELECT pg_catalog.set_config('statement_timeout', "
        "(CASE WHEN setting::integer = 0 THEN %s "
        "ELSE LEAST(setting::integer, %s) END)::text || 'ms', true) "
        "FROM pg_catalog.pg_settings WHERE name = 'statement_timeout'",
        (_SEARCH_TIMEOUT_MS, _SEARCH_TIMEOUT_MS),
    )


def read_endpoint(connection, path, query=""):
    """Read at most limit + 1 rows from a caller-managed PostgreSQL connection."""
    parsed = _parameters(path, query)
    if parsed is None:
        return 404, {"error": "Unknown endpoint"}
    kind, normalized, identity, muxed, reset, limit, after = parsed
    sql, args = _statement(kind, identity, muxed, reset, after, limit)
    rows = connection.execute(sql, args).fetchall()
    matches = []
    for row in rows[:limit]:
        item = {"reset_date": row[0].isoformat(), "ledger_sequence": row[1]}
        if kind != "ledger":
            item["transaction_index"] = row[2]
        if kind in ("ledger", "transaction"):
            item["hash"] = bytes(row[-1]).hex()
        matches.append(item)
    position_count = 2 if kind == "ledger" else 3
    next_cursor = (_cursor_encode(kind, normalized, reset, tuple(rows[limit - 1][:position_count]))
                   if len(rows) > limit else None)
    return 200, {"schema": "stellar-testnet-public-search-v1", "scope": SCOPE,
                 "kind": kind, "query": normalized,
                 "reset": reset.isoformat() if reset else None,
                 "matches": matches, "next_cursor": next_cursor}
