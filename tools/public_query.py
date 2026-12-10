"""Shared public list query validation and opaque cursor encoding."""

import base64
import binascii
import json
import re
from urllib.parse import parse_qs, unquote_plus

DEFAULT_LIMIT = 100
MAX_LIMIT = 1000
MAX_QUERY_LENGTH = 8192


def validate_query_encoding(query):
    """Require bounded, well-formed URL encoding before parsing public input."""
    if not isinstance(query, str) or len(query) > MAX_QUERY_LENGTH:
        raise ValueError("invalid query length")
    if re.search(r"%(?![0-9A-Fa-f]{2})", query):
        raise ValueError("invalid percent encoding")
    decoded = unquote_plus(query, encoding="utf-8", errors="strict")
    if any(ord(character) < 32 or ord(character) == 127 for character in decoded):
        raise ValueError("invalid query character")


def parse_query(query, *, keep_blank_values=True, strict_parsing=True,
                max_num_fields, errors="strict"):
    validate_query_encoding(query)
    return parse_qs(query, keep_blank_values=keep_blank_values,
                    strict_parsing=strict_parsing, max_num_fields=max_num_fields,
                    errors=errors) if query else {}


def parameters(query, allowed):
    parsed = parse_query(query, keep_blank_values=True, strict_parsing=True,
                      max_num_fields=len(allowed), errors="strict") if query else {}
    if any(key not in allowed or len(value) != 1 for key, value in parsed.items()):
        raise ValueError("unknown or repeated parameter")
    return {key: value[0] for key, value in parsed.items()}


def number(value, minimum, maximum):
    if not re.fullmatch(r"[0-9]{1,19}", value):
        raise ValueError("invalid numeric parameter")
    value = int(value)
    if not minimum <= value <= maximum:
        raise ValueError("numeric parameter out of range")
    return value


def page_limit(values):
    return number(values.get("limit", str(DEFAULT_LIMIT)), 1, MAX_LIMIT)


def sort_order(value):
    if value not in ("asc", "desc"):
        raise ValueError("invalid sort order")
    return value


def encode_token(payload):
    return base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ).decode("ascii").rstrip("=")


def decode_token(token):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,2048}", token):
        raise ValueError("invalid cursor")
    try:
        return json.loads(base64.b64decode(
            token + "=" * (-len(token) % 4), altchars=b"-_", validate=True))
    except (ValueError, UnicodeError, binascii.Error, RecursionError) as exc:
        raise ValueError("invalid cursor") from exc
