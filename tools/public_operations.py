"""Read-only, reset-qualified operation listing and detail resources."""

import base64
import binascii
from datetime import date
import json
import re
from public_query import parse_query

from database_pool import connect_public

ROUTE = "/api/v1/operations"
SCHEMA = "stellar-testnet-public-operations-v1"
SCOPE = ("Committed PostgreSQL operation records only. A missing record is not "
         "proof of absent source history or complete imported coverage.")
UINT32 = 4294967295
INT32 = 2147483647
COLUMNS = ("reset_date", "ledger_sequence", "transaction_index", "operation_index")
JOIN = ("archive_operations AS o LEFT JOIN archive_operation_results AS r "
        "USING (reset_date, ledger_sequence, transaction_index, operation_index)")
PROJECTION = ("o.reset_date, o.ledger_sequence, o.transaction_index, "
              "o.operation_index, o.transaction_hash, o.operation_type, r.result_code")


def _number(value, minimum, maximum):
    if not isinstance(value, str) or not re.fullmatch(r"0|[1-9][0-9]{0,9}", value):
        raise ValueError("Invalid integer")
    number = int(value)
    if not minimum <= number <= maximum:
        raise ValueError("Integer out of range")
    return number


def _date(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Invalid reset date")
    return date.fromisoformat(value)


def _hash(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", value):
        raise ValueError("Invalid transaction hash")
    return value.lower()


def _cursor_encode(filters, position):
    payload = [1, *filters, position[0].isoformat(), *position[1:]]
    return base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode("ascii")
    ).decode("ascii").rstrip("=")


def _cursor_decode(token, filters):
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,512}", token):
        raise ValueError("Invalid operation cursor")
    try:
        raw = base64.b64decode(token + "=" * (-len(token) % 4),
                               altchars=b"-_", validate=True)
        payload = json.loads(raw)
    except (ValueError, UnicodeError, binascii.Error) as exc:
        raise ValueError("Invalid operation cursor") from exc
    if (not isinstance(payload, list) or len(payload) != 10
            or type(payload[0]) is not int or payload[0] != 1
            or payload[1:6] != list(filters)
            or base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=") != token):
        raise ValueError("Mismatched operation cursor")
    position = (_date(payload[6]), *payload[7:])
    if (len(position) != 4 or
            any(type(n) is not int or n < low or n > high
                for n, low, high in zip(position[1:], (2, 0, 0),
                                         (UINT32, UINT32, INT32)))):
        raise ValueError("Invalid operation cursor position")
    if filters[0] is not None and position[0].isoformat() != filters[0]:
        raise ValueError("Operation cursor outside reset")
    if filters[1] is not None and position[1] != filters[1]:
        raise ValueError("Operation cursor outside ledger")
    return position


def _route(path):
    if path == ROUTE:
        return None
    if not path.startswith(ROUTE + "/"):
        return False
    parts = path[len(ROUTE) + 1:].split("/")
    if len(parts) != 4:
        raise ValueError("Invalid operation identity")
    return (_date(parts[0]), _number(parts[1], 2, UINT32),
            _number(parts[2], 0, UINT32), _number(parts[3], 0, INT32))


def _parameters(query):
    values = parse_query(query, keep_blank_values=True, strict_parsing=True,
                      max_num_fields=6, errors="strict") if query else {}
    if any(key not in {"reset", "ledger", "type", "hash", "limit", "cursor"}
           or len(items) != 1 for key, items in values.items()):
        raise ValueError("Unknown or repeated operation parameter")
    values = {key: items[0] for key, items in values.items()}
    reset = _date(values["reset"]).isoformat() if "reset" in values else None
    ledger = _number(values["ledger"], 2, UINT32) if "ledger" in values else None
    if ledger is not None and reset is None:
        raise ValueError("Ledger filter requires reset")
    kind = _number(values["type"], 0, INT32) if "type" in values else None
    digest = _hash(values["hash"]) if "hash" in values else None
    limit = _number(values.get("limit", "100"), 1, 100)
    filters = (reset, ledger, kind, digest, None)
    position = _cursor_decode(values["cursor"], filters) if "cursor" in values else None
    return filters, limit, position


def _record(row, include_xdr=False):
    reset, ledger, transaction, operation, digest, kind, result_code = row[:7]
    identifier = (f"operation.html#reset={reset.isoformat()}&ledger={ledger}"
                  f"&hash={bytes(digest).hex()}&position={transaction}&operation={operation}")
    record = {
        "reset_date": reset.isoformat(), "ledger_sequence": ledger,
        "transaction_index": transaction, "operation_index": operation,
        "transaction_hash": bytes(digest).hex(), "operation_type": kind,
        "result_code": result_code, "record_id": identifier,
    }
    if include_xdr:
        record["operation_xdr_base64"] = base64.b64encode(bytes(row[7])).decode("ascii")
        record["result_xdr_base64"] = (
            base64.b64encode(bytes(row[8])).decode("ascii") if row[8] is not None else None
        )
    return record


def operation_page(connection, filters, limit, after=None):
    reset, ledger, kind, digest, _ = filters
    where, args = [], []
    for field, value in (("o.reset_date", reset), ("o.ledger_sequence", ledger),
                         ("o.operation_type", kind)):
        if value is not None:
            where.append(field + " = %s")
            args.append(value)
    if digest is not None:
        where.append("o.transaction_hash = %s")
        args.append(bytes.fromhex(digest))
    if after is not None:
        where.append("(o.reset_date, o.ledger_sequence, o.transaction_index, "
                     "o.operation_index) < (%s, %s, %s, %s)")
        args.extend(after)
    statement = "SELECT " + PROJECTION + " FROM " + JOIN
    if where:
        statement += " WHERE " + " AND ".join(where)
    statement += (" ORDER BY o.reset_date DESC, o.ledger_sequence DESC, "
                  "o.transaction_index DESC, o.operation_index DESC LIMIT %s")
    rows = connection.execute(statement, (*args, limit + 1)).fetchall()
    items = [_record(row) for row in rows[:limit]]
    next_cursor = (_cursor_encode(filters, rows[limit - 1][:4])
                   if len(rows) > limit else None)
    return {"schema": SCHEMA, "scope": SCOPE, "operations": items,
            "next_cursor": next_cursor}


def operation_detail(connection, identity):
    reset, ledger, transaction, operation = identity
    statement = ("SELECT " + PROJECTION +
                 ", o.operation_xdr, r.result_xdr FROM " + JOIN +
                 " WHERE o.reset_date = %s AND o.ledger_sequence = %s"
                 " AND o.transaction_index = %s AND o.operation_index = %s")
    row = connection.execute(statement, identity).fetchone()
    if row is None:
        return 404, {"error": "No imported operation at this reset-qualified position"}
    return 200, {"schema": SCHEMA, "scope": SCOPE,
                 "operation": _record(row, include_xdr=True)}


def read_endpoint(path, query="", connect=None):
    """Validate user input before borrowing a PostgreSQL connection."""
    identity = _route(path)
    if identity is False:
        return 404, {"error": "Unknown endpoint"}
    if identity is not None:
        if query:
            raise ValueError("Operation detail accepts no query parameters")
    else:
        filters, limit, after = _parameters(query)
    factory = connect or connect_public
    try:
        with factory(autocommit=True) as connection:
            with connection.transaction():
                connection.execute("SET TRANSACTION READ ONLY")
                if identity is not None:
                    return operation_detail(connection, identity)
                return 200, operation_page(connection, filters, limit, after)
    except (OSError, TimeoutError, ModuleNotFoundError):
        return 503, {"error": "Public operation database unavailable"}
    except Exception as exc:
        # psycopg is optional for the existing SQLite inventory service.
        if type(exc).__module__.startswith("psycopg"):
            return 503, {"error": "Public operation database unavailable"}
        raise
