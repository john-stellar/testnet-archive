"""Read-only public transaction listing and reset-qualified retrieval.

Only completed envelope/result pairs are visible. Raw canonical XDR remains
available as Base64, while list pages deliberately omit large XDR payloads.
"""

import base64
import binascii
from datetime import date
import json
import re
from public_query import parse_query

from archive_pagination import Cursor, transaction_page
from testnet_backref import MAX_LEDGER, validate_reset_date

ROUTE = "/api/v1/transactions"
SCHEMA = "stellar-testnet-public-transactions-v1"
SCOPE = (
    "Retained, imported transaction envelope/result pairs only. An absent "
    "record does not establish missing upstream history or consensus authenticity."
)
_TOKEN = re.compile(r"[A-Za-z0-9_-]{1,256}\Z")
_NUMBER = re.compile(r"(?:0|[1-9][0-9]*)\Z")
_HASH = re.compile(r"[0-9a-fA-F]{64}\Z")


def _number(raw, low, high):
    if not isinstance(raw, str) or not _NUMBER.fullmatch(raw):
        raise ValueError("Invalid transaction position")
    value = int(raw)
    if not low <= value <= high:
        raise ValueError("Transaction position outside valid bounds")
    return value


def _reset(raw):
    return date.fromisoformat(validate_reset_date(raw))


def _hash(raw):
    if not isinstance(raw, str) or not _HASH.fullmatch(raw):
        raise ValueError("Invalid transaction hash")
    return bytes.fromhex(raw)


def _query(raw, allowed):
    values = parse_query(raw, keep_blank_values=True, strict_parsing=True,
                      max_num_fields=len(allowed), errors="strict") if raw else {}
    if any(key not in allowed or len(value) != 1 for key, value in values.items()):
        raise ValueError("Unknown or repeated transaction parameter")
    return {key: value[0] for key, value in values.items()}


def encode_cursor(cursor):
    if cursor is None:
        return None
    _, scope_reset, _ = cursor.scope
    reset, ledger, index = cursor.position
    payload = [1, scope_reset.isoformat() if scope_reset else None,
               reset.isoformat(), ledger, index]
    return base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode("ascii")
    ).decode("ascii").rstrip("=")


def decode_cursor(token, reset):
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        raise ValueError("Invalid transaction cursor")
    try:
        raw = base64.b64decode(token + "=" * (-len(token) % 4),
                               altchars=b"-_", validate=True)
        payload = json.loads(raw.decode("ascii"))
    except (ValueError, UnicodeError, binascii.Error) as exc:
        raise ValueError("Invalid transaction cursor") from exc
    if (not isinstance(payload, list) or len(payload) != 5
            or type(payload[0]) is not int or payload[0] != 1
            or payload[1] != (reset.isoformat() if reset else None)
            or type(payload[3]) is not int or type(payload[4]) is not int):
        raise ValueError("Invalid transaction cursor scope")
    cursor_reset = _reset(payload[2])
    if (reset is not None and cursor_reset != reset
            or not 2 <= payload[3] <= MAX_LEDGER
            or not 0 <= payload[4] <= MAX_LEDGER):
        raise ValueError("Invalid transaction cursor position")
    cursor = Cursor(("transactions", reset, None),
                    (cursor_reset, payload[3], payload[4]))
    if encode_cursor(cursor) != token:
        raise ValueError("Noncanonical transaction cursor")
    return cursor


def parameters(path, query=""):
    """Parse before opening a database; never fall back to another reset."""
    if path == ROUTE:
        values = _query(query, {"reset", "limit", "cursor"})
        reset = _reset(values["reset"]) if "reset" in values else None
        limit = _number(values.get("limit", "100"), 1, 1000)
        cursor = decode_cursor(values["cursor"], reset) if "cursor" in values else None
        return ("list", reset, limit, cursor)
    if not path.startswith(ROUTE + "/"):
        return None
    parts = path[len(ROUTE) + 1:].split("/")
    if len(parts) != 3:
        raise ValueError("Invalid transaction detail path")
    reset = _reset(parts[0])
    ledger = _number(parts[1], 2, MAX_LEDGER)
    if _HASH.fullmatch(parts[2]):
        if query:
            raise ValueError("Hash lookup does not accept query parameters")
        return ("hash", reset, ledger, _hash(parts[2]))
    index = _number(parts[2], 0, MAX_LEDGER)
    values = _query(query, {"hash"})
    digest = _hash(values["hash"]) if "hash" in values else None
    return ("detail", reset, ledger, index, digest)


def _row(reset, ledger, index, digest):
    reset_text = reset.isoformat()
    hex_hash = bytes(digest).hex()
    return {
        "reset_date": reset_text, "ledger_sequence": ledger,
        "transaction_index": index, "transaction_hash": hex_hash,
        "reference": "transaction.html#reset=" + reset_text +
                     "&ledger=" + str(ledger) + "&hash=" + hex_hash,
    }


def read_endpoint(connection, path, query=""):
    """Return (status, JSON object); the caller owns the read-only connection."""
    requested = parameters(path, query)
    if requested is None:
        return 404, {"error": "Unknown endpoint"}
    if connection is None:
        return 503, {"error": "Imported transaction database is not configured"}
    if requested[0] == "list":
        _, reset, limit, cursor = requested
        page = transaction_page(connection, reset=reset, limit=limit, cursor=cursor)
        return 200, {
            "schema": SCHEMA, "scope": SCOPE,
            "reset": reset.isoformat() if reset is not None else None,
            "transactions": [_row(*entry) for entry in page.rows],
            "next_cursor": encode_cursor(page.next_cursor),
        }

    kind, reset, ledger, identity, *extra = requested
    if kind == "hash":
        statement = (
            "SELECT e.transaction_index, e.transaction_hash, e.envelope_xdr, "
            "r.result_xdr FROM transaction_envelopes e "
            "JOIN transaction_results r USING "
            "(reset_date, ledger_sequence, transaction_index) "
            "WHERE e.reset_date = %s AND e.ledger_sequence = %s "
            "AND e.transaction_hash = %s"
        )
        args = (reset, ledger, identity)
    else:
        statement = (
            "SELECT e.transaction_index, e.transaction_hash, e.envelope_xdr, "
            "r.result_xdr FROM transaction_envelopes e "
            "JOIN transaction_results r USING "
            "(reset_date, ledger_sequence, transaction_index) "
            "WHERE e.reset_date = %s AND e.ledger_sequence = %s "
            "AND e.transaction_index = %s"
        )
        args = (reset, ledger, identity)
    found = connection.execute(statement, args).fetchone()
    if found is None or (kind == "detail" and extra[0] is not None
                         and bytes(found[1]) != extra[0]):
        return 404, {"error": "Transaction not found in retained imported records"}
    index, digest, envelope, result = found
    item = _row(reset, ledger, index, digest)
    item["envelope_xdr"] = base64.b64encode(bytes(envelope)).decode("ascii")
    item["result_xdr"] = base64.b64encode(bytes(result)).decode("ascii")
    return 200, {"schema": SCHEMA, "scope": SCOPE, "transaction": item}
