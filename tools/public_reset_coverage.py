"""Read-only reset and ledger-coverage endpoints for the public v1 API.

Reset discovery, observed source ranges, and imported history have independent
provenance. In particular, a listed filename is not a verified imported ledger.
"""

from collections import defaultdict
from contextlib import closing
from pathlib import Path
import hashlib
import json
import sqlite3

from public_query import decode_token, encode_token, page_limit, parameters, sort_order

from import_selection_coverage import difference, merge_ranges, read_imported_coverage
import testnet_backref as backref

RESETS_ROUTE = "/api/v1/resets"
COVERAGE_ROUTE = "/api/v1/coverage"
SOURCE = "https://aws-public-blockchain.s3.amazonaws.com/v1.1/stellar/ledgers/testnet/"
SCHEMA = "stellar-testnet-public-reset-coverage-v1"
SCOPE = (
    "Reset metadata is from completed upstream discovery; source ranges are "
    "filename observations from a separate completed object scan. Imported "
    "ranges, when configured, are from a trusted published snapshot. None "
    "establish consensus authenticity or the unknown terminal reset tail."
)


def route_parameters(path, query):
    """Accept only canonical reset dates and one optional list filter."""
    for prefix in (RESETS_ROUTE, COVERAGE_ROUTE):
        if path == prefix:
            path_reset = None
        elif path.startswith(prefix + "/"):
            path_reset = backref.validate_reset_date(path[len(prefix) + 1:])
        else:
            continue
        if path_reset is not None and query:
            raise ValueError("detail endpoints do not accept query parameters")
        values = parameters(query, {"reset", "limit", "sort", "cursor"})
        reset = path_reset if path_reset is not None else values.get("reset")
        if reset is not None:
            backref.validate_reset_date(reset)
        return prefix, reset, path_reset is not None
    return None, None, False


def _read_catalog(database, reset):
    """Use a read-only transaction; never create or refresh a catalog."""
    uri = Path(database).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        query = (
            "SELECT reset_date, first_seen_at, last_seen_at, last_checked_at, "
            "upstream_visible, batch_count, size_bytes, "
            "first_available_ledger, last_available_ledger "
            "FROM discovered_resets WHERE source = ?"
        )
        args = [SOURCE]
        if reset is not None:
            query += " AND reset_date = ?"
            args.append(reset)
        rows = connection.execute(query + " ORDER BY reset_date", args)
        return [dict(row, upstream_visible=bool(row["upstream_visible"])) for row in rows]


def _read_source(database, reset):
    """Pin source scan metadata and all its objects to one SQLite snapshot."""
    uri = Path(database).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        scan = connection.execute(
            "SELECT id, observed_at FROM source_scans WHERE source = ? "
            "ORDER BY id DESC LIMIT 1", (SOURCE,),
        ).fetchone()
        if scan is None:
            return None, None, None
        query = (
            "SELECT reset_date, first_ledger, last_ledger, size_bytes "
            "FROM source_objects WHERE source = ? AND last_seen_scan = ?"
        )
        args = [SOURCE, scan["id"]]
        if reset is not None:
            query += " AND reset_date = ?"
            args.append(reset)
        rows = connection.execute(
            query + " ORDER BY reset_date, first_ledger, last_ledger", args
        )
        objects = defaultdict(list)
        for row in rows:
            objects[row["reset_date"]].append(
                (row["first_ledger"], row["last_ledger"], row["size_bytes"])
            )
        return scan["id"], scan["observed_at"], objects


def _count(ranges):
    return sum(last - first + 1 for first, last in ranges)


def _coverage(reset_date, objects, imported):
    observed = objects.get(reset_date, [])
    ranges = merge_ranges((first, last) for first, last, _ in observed)
    gaps = difference([(2, ranges[-1][1])], ranges) if ranges else []
    saved = imported.get(reset_date, []) if imported is not None else None
    return {
        "reset_date": reset_date,
        "listed_object_count": len(observed),
        "listed_compressed_bytes": sum(size for _, _, size in observed),
        "source_ranges": [list(item) for item in ranges],
        "source_ledger_count": _count(ranges),
        "source_missing_ranges": [list(item) for item in gaps],
        "source_assessed_through": ranges[-1][1] if ranges else None,
        "source_tail_unknown": True,
        "imported_state": "known" if imported is not None else "unknown",
        "imported_ranges": [list(item) for item in saved] if saved is not None else None,
        "imported_ledger_count": _count(saved) if saved is not None else None,
        "unimported_source_ranges": [
            list(item) for item in difference(ranges, saved)
        ] if saved is not None else None,
    }


def read_endpoint(source_database, resets_database, imported_snapshot, path, query=""):
    """Return an HTTP status and JSON-compatible response for a public route.

    Neither database is modified. A missing or invalid imported snapshot is
    *unknown*, never an empty import; the reset catalog is required so empty
    source prefixes remain distinguishable from nonexistent resets.
    """
    route, reset, detail = route_parameters(path, query)
    if route is None:
        return 404, {"error": "Unknown endpoint"}
    values = parameters(query, {"reset", "limit", "sort", "cursor"})
    # Preserve the existing complete-list default when no new controls are used.
    limit = page_limit(values) if any(k in values for k in ("limit", "sort", "cursor")) else None
    sort = sort_order(values.get("sort", "asc"))
    cursor = None
    if "cursor" in values:
        cursor = decode_token(values["cursor"])
        if (not isinstance(cursor, list) or len(cursor) != 4
                or cursor[:2] != [1, [route, reset, sort]]
                or not isinstance(cursor[2], str) or len(cursor[2]) != 64
                or not isinstance(cursor[3], str)):
            raise ValueError("invalid or mismatched reset cursor")
        backref.validate_reset_date(cursor[3])
        if reset is not None and cursor[3] != reset:
            raise ValueError("invalid reset cursor position")
    if resets_database is None:
        return 503, {"error": "Reset discovery catalog is not configured"}
    resets = _read_catalog(resets_database, reset)
    scan_id, observed_at, objects = _read_source(source_database, reset)
    if scan_id is None:
        return 503, {"error": "No completed source inventory"}
    if reset is not None and not resets:
        return 404, {"error": "Unknown reset"}
    response = {
        "schema": SCHEMA, "source": SOURCE,
        "source_scan_id": scan_id, "source_observed_at": observed_at,
        "scope": SCOPE,
    }
    if route == RESETS_ROUTE:
        items = resets
    else:
        imported = read_imported_coverage(imported_snapshot) if imported_snapshot else None
        items = [_coverage(row["reset_date"], objects, imported) for row in resets]
    if detail:
        response["reset"] = items[0]
    else:
        # The independently refreshed catalogs and published imported snapshot
        # can change between requests. Bind the cursor to the exact visible
        # collection rather than silently mixing different observations.
        snapshot = hashlib.sha256(json.dumps(
            [scan_id, observed_at, items], sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
        if cursor is not None and cursor[2] != snapshot:
            return 409, {"error": "Archive collection changed; restart pagination"}
        items.sort(key=lambda item: item["reset_date"], reverse=sort == "desc")
        if cursor is not None:
            last = cursor[3]
            if not any(item["reset_date"] == last for item in items):
                raise ValueError("invalid reset cursor position")
            items = [item for item in items if (
                item["reset_date"] > last if sort == "asc" else item["reset_date"] < last
            )]
        response["resets"] = items[:limit]
        response["next_cursor"] = (
            encode_token([1, [route, reset, sort], snapshot, items[limit - 1]["reset_date"]])
            if limit is not None and len(items) > limit else None
        )
    return 200, response
