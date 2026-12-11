"""Script-free, bounded HTML views of retained public archive records."""

from html import escape
from urllib.parse import urlencode
from public_query import parameters

ROOT = "/records"
PAGE_SIZE = 25
KINDS = {
    "ledgers": ("ledger", ("reset_date", "ledger_sequence"),
                ("reset_date", "ledger_sequence", "ledger_hash", "close_time",
                 "ledger_version", "previous_ledger_hash")),
    "transactions": ("transaction", ("reset_date", "ledger_sequence", "transaction_index"),
                     ("reset_date", "ledger_sequence", "transaction_index", "transaction_hash")),
    "operations": ("operation", ("reset_date", "ledger_sequence", "transaction_index",
                                 "operation_index"),
                   ("reset_date", "ledger_sequence", "transaction_index", "operation_index",
                    "transaction_hash", "operation_type", "result_code")),
}


def is_route(path):
    return path in (ROOT, ROOT + "/") or any(
        path == ROOT + "/" + kind or path.startswith(ROOT + "/" + kind + "/")
        for kind in KINDS
    )


def link(path, label):
    return '<a href="' + escape(path, quote=True) + '">' + escape(str(label)) + "</a>"


def record_path(kind, record):
    keys = KINDS[kind][1]
    return ROOT + "/" + kind + "/" + "/".join(str(record[key]) for key in keys)


def label(kind, record):
    singular, keys, _ = KINDS[kind]
    return singular.capitalize() + " " + " / ".join(str(record[key]) for key in keys)


def document(title, body):
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            "<title>" + escape(title) + " · Stellar Testnet Archive</title></head>"
            "<body><header>" + link(ROOT, "Stellar Testnet Archive · Records") +
            "</header><main><h1>" + escape(title) + "</h1>" + body +
            "</main></body></html>").encode("utf-8")


def failure(status):
    messages = {
        400: "Invalid record reference or query.",
        404: "No matching retained imported record was found. This does not establish "
             "absence from historical Testnet.",
        503: "Imported archive data is temporarily unavailable or not configured.",
    }
    return status, document("Record unavailable", "<p>" + messages.get(
        status, "The requested record could not be displayed.") + "</p>")


def render(path, query, readers):
    """Use the existing read-only JSON readers, never browser-local evidence."""
    if path in (ROOT, ROOT + "/"):
        if query:
            return failure(400)
        return 200, document("Discover historical records",
                             "<p>Browse retained imported records by reset-qualified identity.</p><ul>" +
                             "".join("<li>" + link(ROOT + "/" + kind, kind.capitalize()) +
                                     "</li>" for kind in KINDS) + "</ul>")
    kind, _, identity = path[len(ROOT) + 1:].partition("/")
    if kind not in KINDS:
        return failure(404)
    singular, _, fields = KINDS[kind]
    api_path = "/api/v1/" + kind
    try:
        if identity:
            if query:
                return failure(400)
            status, payload = readers[kind](api_path + "/" + identity, "")
        else:
            if path != ROOT + "/" + kind:
                return failure(404)
            filters = parameters(query, {"reset", "cursor"})
            status, payload = readers[kind](api_path, urlencode({**filters, "limit": PAGE_SIZE}))
    except (ValueError, UnicodeError):
        return failure(400)
    if status != 200:
        return failure(status)

    scope = "<p>" + escape(str(payload["scope"])) + "</p>"
    if identity:
        record = payload[singular]
        title = label(kind, record)
        body = scope + "<dl>" + "".join(
            "<dt>" + escape(field.replace("_", " ").capitalize()) + "</dt><dd>" +
            escape(str(record[field]) if record[field] is not None else "Not available") +
            "</dd>" for field in fields if field in record
        ) + "</dl><p>" + link(ROOT + "/" + kind, "Browse " + kind) + "</p>"
        if kind != "ledgers":
            body += "<p>" + link(record_path("ledgers", record), "Containing ledger") + "</p>"
        if kind == "operations":
            body += "<p>" + link(record_path("transactions", record), "Containing transaction") + "</p>"
        return 200, document(title, body)

    records = payload[kind]
    body = scope
    if records:
        body += "<ul>" + "".join("<li>" + link(record_path(kind, record), label(kind, record)) +
                                 "</li>" for record in records) + "</ul>"
    else:
        body += "<p>No matching retained imported records on this page.</p>"
    if payload.get("next_cursor"):
        next_query = urlencode({**filters, "cursor": payload["next_cursor"]})
        body += "<p>" + link(ROOT + "/" + kind + "?" + next_query, "Next page") + "</p>"
    return 200, document(kind.capitalize(), body)
