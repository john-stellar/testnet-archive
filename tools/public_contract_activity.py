"""Read-only, reset-qualified public contract activity from persisted PostgreSQL."""

import base64
import binascii
from datetime import date
import json
import re
from public_query import parse_query

from archive_pagination import Cursor, MAX_PAGE_SIZE, UINT32_MAX, activity_page
from database_pool import connect_public
from testnet_backref import validate_reset_date

ROUTE = "/api/v1/contracts"
SCHEMA = "stellar-testnet-public-contract-activity-v1"
SCOPE = ("Persisted typed contract references, including references in failed "
         "transactions; not proof of deployment, invocation, state changes, "
         "complete imported coverage, or consensus authenticity.")
_CURSOR = re.compile(r"[A-Za-z0-9_-]{1,512}\Z")
_NUMBER = re.compile(r"(?:0|[1-9][0-9]*)\Z")
_ADDRESS = re.compile(r"C[A-Z2-7]{55}\Z")


def _contract(raw):
    """Decode a canonical Stellar contract StrKey without a network request."""
    if not isinstance(raw, str) or not _ADDRESS.fullmatch(raw):
        raise ValueError("Invalid Stellar contract address")
    # StrKey's version byte 2 << 3 identifies a contract; the payload is 32 bytes.
    try:
        decoded = base64.b32decode(raw, casefold=False)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Invalid Stellar contract address") from exc
    if len(decoded) != 35 or decoded[0] != (2 << 3):
        raise ValueError("Invalid Stellar contract address")
    # Stellar StrKey uses little-endian CRC-16/XMODEM over version + payload.
    checksum = 0
    for byte in decoded[:-2]:
        checksum ^= byte << 8
        for _ in range(8):
            checksum = ((checksum << 1) ^ (0x1021 if checksum & 0x8000 else 0)) & 0xffff
    if decoded[-2:] != checksum.to_bytes(2, "little"):
        raise ValueError("Invalid Stellar contract address checksum")
    if base64.b32encode(decoded).decode("ascii").rstrip("=") != raw:
        raise ValueError("Noncanonical Stellar contract address")
    return decoded[1:33]


def _number(raw, minimum, maximum):
    if len(raw) > 20 or not _NUMBER.fullmatch(raw):
        raise ValueError("Invalid contract activity page size")
    value = int(raw)
    if not minimum <= value <= maximum:
        raise ValueError("Contract activity page size out of range")
    return value


def _reset(raw):
    return date.fromisoformat(validate_reset_date(raw))


def encode_cursor(cursor):
    """Opaque canonical token, bound to contract, reset, and history level."""
    kind, reset, identity = cursor.scope
    payload = [1, kind, identity.hex(), reset.isoformat() if reset else None,
               cursor.position[0].isoformat(), *cursor.position[1:]]
    return base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode("ascii")
    ).decode("ascii").rstrip("=")


def decode_cursor(raw, contract, reset, transactions):
    if not _CURSOR.fullmatch(raw):
        raise ValueError("Invalid contract activity cursor")
    try:
        decoded = base64.b64decode(raw + "=" * (-len(raw) % 4),
                                   altchars=b"-_", validate=True)
        values = json.loads(decoded)
    except (ValueError, UnicodeError, binascii.Error) as exc:
        raise ValueError("Invalid contract activity cursor") from exc
    level = "transaction" if transactions else "ledger"
    if (not isinstance(values, list) or len(values) != (7 if transactions else 6)
            or type(values[0]) is not int or values[0] != 1
            or values[1:4] != ["contract:" + level, contract.hex(),
                               reset.isoformat() if reset else None]
            or type(values[4]) is not str
            or any(type(n) is not int or not 0 <= n <= UINT32_MAX for n in values[5:])):
        raise ValueError("Invalid contract activity cursor scope")
    position_date = _reset(values[4])
    if values[5] < 2 or (reset is not None and position_date != reset):
        raise ValueError("Invalid contract activity cursor position")
    cursor = Cursor(("contract:" + level, reset, contract),
                    (position_date, *values[5:]))
    if encode_cursor(cursor) != raw:
        raise ValueError("Noncanonical contract activity cursor")
    return cursor


def parameters(path, query):
    """Allow /contracts/{C-address}/activity[/transactions|ledgers]."""
    if not path.startswith(ROUTE + "/"):
        return None
    parts = path[len(ROUTE) + 1:].split("/")
    if len(parts) not in (2, 3) or parts[1] != "activity" or (len(parts) == 3 and
            parts[2] not in ("transactions", "ledgers")):
        return None
    contract = _contract(parts[0])
    transactions = len(parts) == 2 or parts[2] == "transactions"
    values = parse_query(query, keep_blank_values=True, strict_parsing=True,
                      max_num_fields=3, errors="strict") if query else {}
    if any(key not in {"reset", "limit", "cursor"} or len(v) != 1
           for key, v in values.items()):
        raise ValueError("Unknown or repeated contract activity parameter")
    reset = _reset(values["reset"][0]) if "reset" in values else None
    limit = _number(values.get("limit", ["100"])[0], 1, MAX_PAGE_SIZE)
    cursor = (decode_cursor(values["cursor"][0], contract, reset, transactions)
              if "cursor" in values else None)
    return parts[0], contract, reset, transactions, limit, cursor


def read_endpoint(dsn, path, query="", *, connect=connect_public):
    values = parameters(path, query)
    if values is None:
        return 404, {"error": "Unknown endpoint"}
    address, contract, reset, transactions, limit, cursor = values
    if dsn is None:
        return 503, {"error": "Imported contract activity unavailable"}
    with connect(dsn) as connection:
        with connection.transaction():
            connection.execute("SET TRANSACTION READ ONLY")
            page = activity_page(connection, "contract", contract, reset=reset,
                                 transactions=transactions, limit=limit, cursor=cursor)
            entries = []
            for row in page.rows:
                entry = {"reset_date": row[0].isoformat(), "ledger_sequence": row[1]}
                if transactions:
                    entry["transaction_index"] = row[2]
                entries.append(entry)
            return 200, {"schema": SCHEMA, "scope": SCOPE,
                         "contract": address,
                         "activity_level": "transactions" if transactions else "ledgers",
                         "activity": entries,
                         "next_cursor": encode_cursor(page.next_cursor)
                         if page.next_cursor else None}
