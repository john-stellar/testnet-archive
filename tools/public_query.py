"""Shared public list query validation and opaque cursor encoding."""

import base64
import binascii
import json
import re
from urllib.parse import parse_qs

DEFAULT_LIMIT = 100
MAX_LIMIT = 1000


def parameters(query, allowed):
    parsed = parse_qs(query, keep_blank_values=True, strict_parsing=True,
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
