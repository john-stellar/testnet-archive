"""Stable, safe errors shared by versioned public archive routes."""
from http import HTTPStatus

# Preserve already published v1 category codes; the specific reason and
# numeric HTTP status are additive fields.
CATEGORY_CODES = {
    400: "invalid_request", 404: "not_found", 405: "method_not_allowed",
    409: "conflict", 422: "response_too_large", 429: "rate_limited", 500: "internal_error", 503: "unavailable",
}
ERRORS = {
    "invalid_query": (400, "Invalid public API query"),
    "unexpected_query": (400, "Unexpected query"),
    "not_found": (404, "Unknown endpoint"),
    "unknown_reset": (404, "Unknown reset"),
    "unknown_contract_event": (404, "Unknown contract event"),
    "operation_not_found": (404, "No imported operation at this reset-qualified position"),
    "method_not_allowed": (405, "Read-only endpoint"),
    "inventory_changed": (409, "Inventory changed; restart pagination"),
    "collection_changed": (409, "Archive collection changed; restart pagination"),
    "response_too_large": (422, "Response exceeds the size limit; request a smaller page"),
    "rate_limited": (429, "Public API rate limit exceeded"),
    "internal_error": (500, "Internal server error"),
    "catalog_unavailable": (503, "Public catalog unavailable"),
    "no_completed_inventory": (503, "No completed source inventory"),
    "reset_catalog_unconfigured": (503, "Reset discovery catalog is not configured"),
    "contract_activity_unavailable": (503, "Imported contract activity unavailable"),
    "archive_unconfigured": (503, "PostgreSQL archive is not configured"),
    "archive_driver_unavailable": (503, "PostgreSQL archive driver unavailable"),
    "archive_unavailable": (503, "PostgreSQL archive unavailable"),
    "evidence_unconfigured": (503, "Evidence database is not configured"),
    "evidence_unavailable": (503, "Evidence database unavailable"),
    "operations_unconfigured": (503, "Public operation database is not configured"),
    "operations_unavailable": (503, "Public operation database unavailable"),
    "transactions_unconfigured": (503, "Imported transaction database is not configured"),
    "transactions_unavailable": (503, "Imported transaction database unavailable"),
    "transaction_not_found": (404, "Transaction not found in retained imported records"),
    "account_activity_unavailable": (503, "Imported account activity unavailable"),
    "search_unconfigured": (503, "Public search database is not configured"),
    "search_unavailable": (503, "Public search database unavailable"),
    "manifest_unconfigured": (503, "Manifest publication is not configured"),
    "manifest_not_found": (404, "Manifest not published"),
    "manifest_catalog_changed": (409, "Manifest catalog changed; restart pagination"),
    "manifest_unavailable": (503, "Manifest publication unavailable"),
    "invalid_manifest_query": (400, "Invalid manifest query"),
}
DEFAULT_DETAILS = {
    400: "invalid_query", 404: "not_found", 405: "method_not_allowed",
    409: "inventory_changed", 422: "response_too_large", 429: "rate_limited", 500: "internal_error", 503: "catalog_unavailable",
}
MESSAGE_CODES = {value: code for code, value in ERRORS.items()}


def error_payload(status, detail_code=None, message=None):
    """Emit only registered public messages or a standard HTTP phrase."""
    if detail_code not in ERRORS or ERRORS[detail_code][0] != status:
        detail_code = MESSAGE_CODES.get((status, message), DEFAULT_DETAILS.get(status))
    if detail_code is not None:
        safe_message = ERRORS[detail_code][1]
    else:
        detail_code = "http_error"
        try:
            safe_message = HTTPStatus(status).phrase
        except ValueError:
            safe_message = "HTTP error"
    return {"error": {"code": CATEGORY_CODES.get(status, "http_error"),
                      "message": safe_message, "detail_code": detail_code,
                      "status": status}}


def api_error(detail_code):
    status = ERRORS[detail_code][0]
    return status, error_payload(status, detail_code)


def error_response(status, message):
    return status, error_payload(status, message=message)
