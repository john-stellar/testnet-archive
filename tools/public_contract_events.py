"""Read-only, reset-qualified PostgreSQL contract-event endpoints.

Only committed events are exposed. Diagnostic observations are separate
evidence and are deliberately excluded from this interface.
"""

from contextlib import closing
from database_pool import connect_public
import re
from public_query import parse_query

import testnet_backref as backref

ROUTE = "/api/v1/contract-events"
SCHEMA = "stellar-testnet-contract-events-v1"
SCOPE = "Imported committed event XDR; not diagnostic evidence or consensus authenticity."
MAX_POSITION = 2**32 - 1
CONTRACT = re.compile(r"C[A-Z2-7]{55}\Z")
EVENT_COLUMNS = (
    "e.id, e.reset_date, e.ledger_sequence, e.transaction_index, "
    "e.event_stream, e.event_index, e.event_type, e.contract_id, e.event_xdr"
)


def number(value, minimum=0, maximum=MAX_POSITION):
    if not isinstance(value, str) or not re.fullmatch(r"(0|[1-9][0-9]{0,18})", value):
        raise ValueError("invalid unsigned position")
    result = int(value)
    if not minimum <= result <= maximum:
        raise ValueError("position out of range")
    return result


def parameters(path, query):
    """Validate the entire request before acquiring a database connection."""
    if path == ROUTE:
        identifier = None
    elif path.startswith(ROUTE + "/"):
        identifier = number(path[len(ROUTE) + 1:], 1, 2**63 - 1)
    else:
        return None
    allowed = {
        "reset", "ledger", "transaction", "contract", "stream", "type",
        "event", "limit", "after",
    }
    values = parse_query(query, keep_blank_values=True, strict_parsing=True,
                      max_num_fields=len(allowed), errors="strict") if query else {}
    if any(key not in allowed or len(value) != 1 for key, value in values.items()):
        raise ValueError("unknown or repeated parameter")
    values = {key: value[0] for key, value in values.items()}
    if identifier is not None and values:
        raise ValueError("detail endpoints do not accept query parameters")
    if "reset" not in values and identifier is None:
        raise ValueError("reset is required")
    if "reset" in values:
        backref.validate_reset_date(values["reset"])
    for field, minimum, maximum in (
        ("ledger", 2, MAX_POSITION), ("transaction", 0, MAX_POSITION),
        ("event", 0, MAX_POSITION), ("limit", 1, 100),
        ("after", 0, 2**63 - 1),
    ):
        if field in values:
            values[field] = number(values[field], minimum, maximum)
    if values.get("stream", "transaction") not in {"transaction", "ledger", "all"}:
        raise ValueError("invalid event stream")
    if "type" in values and values["type"] not in {"contract", "system"}:
        raise ValueError("invalid event type")

    if "contract" in values:
        contract = values["contract"]
        if not CONTRACT.fullmatch(contract):
            raise ValueError("invalid contract address")
        from stellar_sdk import StrKey
        if not StrKey.is_valid_contract(contract):
            raise ValueError("invalid contract address")
        values["contract"] = bytes(StrKey.decode_contract(contract))
    return identifier, values


def statement(filters):
    """Return a bounded, parameterized keyset query, not a SQL string from input."""
    where = ["e.reset_date = %s"]
    args = [filters["reset"]]
    if "ledger" in filters:
        where.append("e.ledger_sequence = %s")
        args.append(filters["ledger"])
    if "transaction" in filters:
        where.append("e.transaction_index = %s")
        args.append(filters["transaction"])
    if "contract" in filters:
        where.append("e.contract_id = %s")
        args.append(filters["contract"])
    if filters.get("stream", "transaction") != "all":
        where.append("e.event_stream = %s")
        args.append(filters.get("stream", "transaction"))
    if "type" in filters:
        where.append("e.event_type = %s")
        args.append(1 if filters["type"] == "contract" else 0)
    if "event" in filters:
        where.append("e.event_index = %s")
        args.append(filters["event"])
    if "after" in filters:
        where.append("e.id > %s")
        args.append(filters["after"])
    sql = (
        "SELECT " + EVENT_COLUMNS + " FROM archive_contract_events e WHERE " +
        " AND ".join(where) + " ORDER BY e.id LIMIT %s"
    )
    args.append(filters.get("limit", 50) + 1)
    return sql, args


def event_record(row, topics):
    from stellar_sdk import StrKey
    (identifier, reset, ledger, position, stream, event_index, event_type,
     contract_id, event_xdr) = row
    return {
        "id": identifier, "reset_date": str(reset),
        "ledger_sequence": ledger, "transaction_index": position,
        "event_stream": stream, "event_index": event_index,
        "event_type": "contract" if event_type == 1 else "system",
        "contract": StrKey.encode_contract(bytes(contract_id)) if contract_id is not None else None,
        "event_xdr": bytes(event_xdr).hex(),
        "topics": [{"index": index, "xdr": bytes(payload).hex()}
                   for index, payload in topics],
    }


def read_endpoint(dsn, path, query="", *, connect=None):
    """Read one committed snapshot; never manufacture absent or diagnostic data."""
    parsed = parameters(path, query)
    if parsed is None:
        return 404, {"error": "Unknown endpoint"}
    if not dsn and connect is None:
        return 503, {"error": "PostgreSQL archive is not configured"}
    if connect is not None:
        return _read_events(dsn, parsed, lambda value: closing(connect(value)))
    try:
        import psycopg
    except ImportError:
        return 503, {"error": "PostgreSQL archive driver unavailable"}
    try:
        return _read_events(dsn, parsed, connect_public)
    except psycopg.Error:
        return 503, {"error": "PostgreSQL archive unavailable"}


def _read_events(dsn, parsed, connect):
    identifier, filters = parsed
    with connect(dsn) as connection:
        with connection.transaction():
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            if identifier is not None:
                rows = connection.execute(
                    "SELECT " + EVENT_COLUMNS +
                    " FROM archive_contract_events e WHERE e.id = %s",
                    (identifier,)
                ).fetchall()
                limit = 1
            else:
                sql, args = statement(filters)
                rows = connection.execute(sql, args).fetchall()
                limit = filters.get("limit", 50)
            selected = rows[:limit]
            identifiers = [row[0] for row in selected]
            topics = {identifier: [] for identifier in identifiers}
            if identifiers:
                topic_rows = connection.execute(
                    "SELECT event_id, topic_index, topic_xdr "
                    "FROM archive_contract_event_topics WHERE event_id = ANY(%s) "
                    "ORDER BY event_id, topic_index",
                    (identifiers,),
                ).fetchall()
                for event_id, index, payload in topic_rows:
                    topics[event_id].append((index, payload))
            records = [event_record(row, topics[row[0]]) for row in selected]
    if identifier is not None:
        if not records:
            return 404, {"error": "Unknown contract event"}
        return 200, {"schema": SCHEMA, "scope": SCOPE, "event": records[0]}
    return 200, {
        "schema": SCHEMA, "scope": SCOPE, "events": records,
        "next_after": records[-1]["id"] if len(rows) > limit else None,
    }
