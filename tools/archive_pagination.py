"""Bounded, indexed keyset reads for reset-qualified PostgreSQL archive histories."""

from dataclasses import dataclass
from datetime import date
import re

from public_query import MAX_LIMIT, sort_order

MAX_PAGE_SIZE = MAX_LIMIT
UINT32_MAX = 2**32 - 1
_ACTIVITY = {
    "account": ("account", "account_id"),
    "asset": ("asset", "asset_key"),
    "contract": ("contract", "contract_id"),
}
_ASSET = re.compile(
    r"native|credit:[A-Za-z0-9]{1,12}:[0-9a-f]{64}|(?:pool|contract):[0-9a-f]{64}"
)


@dataclass(frozen=True)
class Cursor:
    scope: tuple
    position: tuple


@dataclass(frozen=True)
class Page:
    rows: tuple
    next_cursor: Cursor | None


def _valid_position(position, columns, minimum):
    return (isinstance(position, tuple) and len(position) == len(columns)
            and type(position[0]) is date
            and all(type(n) is int and low <= n <= UINT32_MAX
                    for n, low in zip(position[1:], (minimum, 0))))


def _statement(table, columns, projection, reset, identity_column, identity,
               position, limit, sort="desc"):
    direction = sort_order(sort).upper()
    operator = "<" if direction == "DESC" else ">"
    # All identifiers and projections are fixed by the callers below, never
    # interpolated from a request. Every data value is a bound parameter.
    clauses, args = [], []
    if identity_column:
        clauses.append(identity_column + " = %s")
        args.append(identity)
    if reset is not None:
        clauses.append("reset_date = %s")
        args.append(reset)
    if position is not None:
        keys = columns if reset is None else columns[1:]
        values = position if reset is None else position[1:]
        if len(keys) == 1:
            clauses.append(keys[0] + f" {operator} %s")
        else:
            clauses.append("(" + ", ".join(keys) + f") {operator} (" +
                           ", ".join(["%s"] * len(keys)) + ")")
        args.extend(values)
    query = "SELECT " + ", ".join(projection) + " FROM " + table
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY " + ", ".join(key + " " + direction for key in columns)
    return query + " LIMIT %s", (*args, limit + 1)


def _page(connection, *, table, columns, projection, kind, reset, identity_column=None,
          identity=None, minimum=2, limit=100, cursor=None, sort="desc"):
    if type(limit) is not int or not 1 <= limit <= MAX_PAGE_SIZE:
        raise ValueError("Invalid page limit")
    if reset is not None and type(reset) is not date:
        raise ValueError("Invalid reset date")
    sort = sort_order(sort)
    scope = (kind, reset, identity) if sort == "desc" else (kind, reset, identity, sort)
    position = None
    if cursor is not None:
        if (not isinstance(cursor, Cursor) or cursor.scope != scope
                or not _valid_position(cursor.position, columns, minimum)
                or (reset is not None and cursor.position[0] != reset)):
            raise ValueError("Invalid or mismatched archive cursor")
        position = cursor.position
    query, args = _statement(table, columns, projection, reset, identity_column,
                             identity, position, limit, sort)
    rows = connection.execute(query, args).fetchall()
    continuation = (Cursor(scope, tuple(rows[limit - 1][:len(columns)]))
                    if len(rows) > limit else None)
    return Page(tuple(rows[:limit]), continuation)


def ledger_page(connection, *, reset=None, limit=100, cursor=None, sort="desc"):
    """List ledger metadata newest first; omit large XDR payloads."""
    columns = ("reset_date", "ledger_sequence")
    return _page(connection, table="archive_ledger_headers", columns=columns,
                 projection=columns + ("ledger_hash", "close_time", "ledger_version"),
                 kind="ledgers", reset=reset, minimum=1, limit=limit, cursor=cursor, sort=sort)


def transaction_page(connection, *, reset=None, limit=100, cursor=None, sort="desc"):
    """List completed envelope/result pairs in reverse application order."""
    columns = ("reset_date", "ledger_sequence", "transaction_index")
    return _page(connection,
                 table="transaction_envelopes JOIN transaction_results "
                       "USING (reset_date, ledger_sequence, transaction_index)",
                 columns=columns, projection=columns + ("transaction_hash",),
                 kind="transactions", reset=reset, limit=limit, cursor=cursor, sort=sort)


def activity_page(connection, kind, identity, *, reset=None, transactions=True,
                  limit=100, cursor=None, sort="desc"):
    """List typed account, asset, or contract references (not successful transfers)."""
    if not isinstance(kind, str) or kind not in _ACTIVITY or type(transactions) is not bool:
        raise ValueError("Invalid activity kind")
    if kind == "asset":
        if not isinstance(identity, str) or not _ASSET.fullmatch(identity):
            raise ValueError("Invalid asset identity")
    elif not isinstance(identity, bytes) or len(identity) != 32:
        raise ValueError("Invalid activity identity")
    prefix, identity_column = _ACTIVITY[kind]
    level = "transaction" if transactions else "ledger"
    columns = ("reset_date", "ledger_sequence")
    if transactions:
        columns += ("transaction_index",)
    return _page(connection, table=prefix + "_" + level + "_activity",
                 columns=columns, projection=columns, kind=kind + ":" + level,
                 reset=reset, identity_column=identity_column, identity=identity,
                 limit=limit, cursor=cursor, sort=sort)
