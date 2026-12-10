"""Read-only HTTP routes for indexed, reset-qualified account references."""

import base64
import binascii
from datetime import date
import json
import re
from public_query import parse_query

from archive_pagination import Cursor, Page, MAX_PAGE_SIZE, UINT32_MAX, activity_page
import testnet_backref as backref

ROUTE = "/api/v1/accounts"
SCHEMA = "stellar-testnet-account-activity-v1"
SCOPE = (
    "Imported typed account references only. These records do not establish "
    "account existence, authorization, successful transfers, complete reset "
    "coverage, or consensus authenticity."
)
_ACCOUNT = re.compile(r"(?:G[A-Z2-7]{55}|M[A-Z2-7]{68})\Z")
_TOKEN = re.compile(r"[A-Za-z0-9_-]{1,512}\Z")


def decode_account(address):
    """Require a canonical checksummed Stellar Ed25519 G address."""
    if not isinstance(address, str) or not _ACCOUNT.fullmatch(address):
        raise ValueError("Invalid account address")
    try:
        data = base64.b32decode(address + "=" * (-len(address) % 8), casefold=False)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Invalid account address") from exc
    if (len(data), data[0]) != ((35, 48) if address[0] == "G" else (43, 96)):
        raise ValueError("Invalid account address")
    crc = 0
    for byte in data[:-2]:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ (0x1021 if crc & 0x8000 else 0)) & 0xffff
    if data[-2:] != crc.to_bytes(2, "little"):
        raise ValueError("Invalid account checksum")
    if base64.b32encode(data).decode("ascii").rstrip("=") != address:
        raise ValueError("Noncanonical account address")
    if address[0] == "M":
        return data[1:33], int.from_bytes(data[33:41], "big")
    return data[1:-2]


def encode_cursor(cursor, address, transactions):
    """Serialize a bounded, query-scoped keyset position, never a Python object."""
    if cursor is None:
        return None
    payload = [1, address, "transactions" if transactions else "ledgers",
               cursor.scope[1].isoformat() if cursor.scope[1] is not None else None,
               cursor.position[0].isoformat(), *cursor.position[1:]]
    return base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode("ascii")
    ).decode("ascii").rstrip("=")


def decode_cursor(value, address, transactions, reset):
    if not isinstance(value, str) or not _TOKEN.fullmatch(value):
        raise ValueError("Invalid activity cursor")
    try:
        raw = base64.b64decode(value + "=" * (-len(value) % 4),
                               altchars=b"-_", validate=True)
        payload = json.loads(raw)
    except (ValueError, UnicodeError, binascii.Error) as exc:
        raise ValueError("Invalid activity cursor") from exc
    if (not isinstance(payload, list) or len(payload) != (7 if transactions else 6)
            or type(payload[0]) is not int or payload[0] != 1
            or payload[1:4] != [address, "transactions" if transactions else "ledgers",
                               reset.isoformat() if reset is not None else None]
            or not isinstance(payload[4], str)):
        raise ValueError("Invalid activity cursor scope")
    try:
        position_date = date.fromisoformat(payload[4])
    except ValueError as exc:
        raise ValueError("Invalid activity cursor date") from exc
    if position_date.isoformat() != payload[4] or (reset and position_date != reset):
        raise ValueError("Invalid activity cursor reset")
    numbers = payload[5:]
    if any(type(n) is not int or not low <= n <= UINT32_MAX
           for n, low in zip(numbers, (2, 0))):
        raise ValueError("Invalid activity cursor position")
    return position_date, *numbers


def parameters(path, query):
    """Accept only /accounts/{G-address}/activity[/transactions|ledgers]."""
    parts = path.split("/")
    if len(parts) not in (6, 7) or parts[:4] != ["", "api", "v1", "accounts"]:
        return None
    if parts[5] != "activity" or (len(parts) == 7 and
                                  parts[6] not in ("transactions", "ledgers")):
        return None
    address = parts[4]
    identity = decode_account(address)
    transactions = len(parts) == 6 or parts[6] == "transactions"
    params = parse_query(query, keep_blank_values=True, strict_parsing=True,
                      max_num_fields=3, errors="strict") if query else {}
    if any(key not in ("reset", "limit", "cursor") or len(values) != 1
           for key, values in params.items()):
        raise ValueError("Unknown or repeated account parameter")
    reset = None
    if "reset" in params:
        backref.validate_reset_date(params["reset"][0])
        reset = date.fromisoformat(params["reset"][0])
    limit = params.get("limit", ["100"])[0]
    if not re.fullmatch(r"[0-9]{1,4}", limit) or not 1 <= int(limit) <= MAX_PAGE_SIZE:
        raise ValueError("Invalid page limit")
    cursor = None
    if "cursor" in params:
        position = decode_cursor(params["cursor"][0], address, transactions, reset)
        kind = ("muxed" if address[0] == "M" else "account")
        cursor = Cursor((kind + ":" + ("transaction" if transactions else "ledger"),
                         reset, identity), position)
    return address, identity, transactions, reset, int(limit), cursor



def muxed_activity_page(connection, identity, *, reset, transactions, limit, cursor):
    """Use the exact account and unsigned muxed ID, never a base-key-only lookup."""
    account, muxed_id = identity
    level = "transaction" if transactions else "ledger"
    columns = ("reset_date", "ledger_sequence")
    if transactions:
        columns += ("transaction_index",)
    scope = ("muxed:" + level, reset, identity)
    if cursor is not None and cursor.scope != scope:
        raise ValueError("Invalid muxed account cursor")
    clauses = ["account_id = %s", "muxed_id = %s"]
    values = [account, muxed_id]
    if reset is not None:
        clauses.append("reset_date = %s")
        values.append(reset)
    if cursor is not None:
        keys = columns[1:] if reset is not None else columns
        position = cursor.position[1:] if reset is not None else cursor.position
        if len(keys) == 1:
            clauses.append(keys[0] + " < %s")
        else:
            clauses.append("(" + ", ".join(keys) + ") < (" +
                           ", ".join(["%s"] * len(keys)) + ")")
        values.extend(position)
    query = ("SELECT " + ", ".join(columns) + " FROM muxed_account_" + level +
             "_activity WHERE " + " AND ".join(clauses) + " ORDER BY " +
             ", ".join(key + " DESC" for key in columns) + " LIMIT %s")
    rows = connection.execute(query, (*values, limit + 1)).fetchall()
    next_cursor = (Cursor(scope, tuple(rows[limit - 1][:len(columns)]))
                   if len(rows) > limit else None)
    return Page(tuple(rows[:limit]), next_cursor)


def read_endpoint(pool, path, query=""):
    parsed = parameters(path, query)
    if parsed is None:
        return 404, {"error": "Unknown endpoint"}
    address, identity, transactions, reset, limit, cursor = parsed
    if pool is None:
        return 503, {"error": "Imported account activity unavailable"}
    # Each request owns a bounded read-only transaction, never spanning pages.
    with pool.connection() as connection:
        with connection.transaction():
            connection.execute("SET TRANSACTION READ ONLY")
            if address[0] == "M":
                page = muxed_activity_page(connection, identity, reset=reset,
                                           transactions=transactions, limit=limit,
                                           cursor=cursor)
            else:
                page = activity_page(connection, "account", identity, reset=reset,
                                     transactions=transactions, limit=limit, cursor=cursor)
    items = []
    for row in page.rows:
        item = {"reset_date": row[0].isoformat(), "ledger_sequence": row[1]}
        if transactions:
            item["transaction_index"] = row[2]
        items.append(item)
    return 200, {
        "schema": SCHEMA, "scope": SCOPE, "account": address,
        "kind": "transactions" if transactions else "ledgers",
        "reset": reset.isoformat() if reset is not None else None,
        "activity": items,
        "next_cursor": encode_cursor(page.next_cursor, address, transactions),
    }
