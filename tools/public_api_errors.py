"""Stable, safe error responses shared by versioned public archive routes."""
from http import HTTPStatus

ERRORS = {
    "invalid_query": (400, "Invalid public API query"),
    "not_found": (404, "Unknown endpoint"),
    "unknown_reset": (404, "Unknown reset"),
    "method_not_allowed": (405, "Read-only endpoint"),
    "inventory_changed": (409, "Inventory changed; restart pagination"),
    "internal_error": (500, "Internal server error"),
    "catalog_unavailable": (503, "Public catalog unavailable"),
    "no_completed_inventory": (503, "No completed source inventory"),
    "reset_catalog_unconfigured": (503, "Reset discovery catalog is not configured"),
}

DEFAULT_CODES = {
    400: "invalid_query",
    404: "not_found",
    405: "method_not_allowed",
    409: "inventory_changed",
    500: "internal_error",
    503: "catalog_unavailable",
}


def error_payload(status, code=None):
    """Keep the legacy error string, with a stable code and numeric HTTP status.

    Only registered public messages or standard HTTP phrases may cross the
    HTTP boundary; never reflect exceptions, request input, or database paths.
    """
    if code not in ERRORS or ERRORS[code][0] != status:
        code = DEFAULT_CODES.get(status)
    if code is not None:
        message = ERRORS[code][1]
    else:
        code = "http_error"
        try:
            message = HTTPStatus(status).phrase
        except ValueError:
            message = "HTTP error"
    return {"error": message, "code": code, "status": status}


def api_error(code):
    """Return the same (status, payload) pair used by successful routes."""
    status = ERRORS[code][0]
    return status, error_payload(status, code)
