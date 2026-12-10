"""Read-only publication of original, independently pinned archive manifests."""

from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from public_query import parse_query

from datalake_discovery import object_key
import testnet_backref as backref

ROUTE = "/api/v1/manifests"
SCHEMA = "stellar-testnet-public-manifests-v1"
MAX_CATALOG = 8 * 1024 * 1024
MAX_MANIFEST = 256 * 1024
SCOPE = "Published manifest byte integrity only; not consensus authenticity."


def digest(value):
    if not isinstance(value, str) or not backref.HEX_SHA256.fullmatch(value):
        raise ValueError("invalid SHA-256")
    return value


def invalid_constant(value):
    raise ValueError("invalid JSON constant")


def parse(raw):
    return json.loads(raw.decode("utf-8"), object_pairs_hook=backref.unique_keys,
                      parse_constant=invalid_constant)


def read_public(root, name, limit):
    """Read only a bounded regular file directly inside the trusted root."""
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                     dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
                raise ValueError("invalid publication file size or type")
            raw = stream.read(limit + 1)
            if len(raw) != info.st_size:
                raise ValueError("publication file changed during read")
            return raw
    finally:
        os.close(directory)


def parameters(query):
    values = parse_query(query, keep_blank_values=True, strict_parsing=True,
                      max_num_fields=6, errors="strict") if query else {}
    if any(k not in {"reset", "key", "sha256", "limit", "offset", "catalog_sha256"}
           or len(v) != 1 for k, v in values.items()):
        raise ValueError("unknown or repeated parameter")
    p = {k: v[0] for k, v in values.items()}
    reset, key, sha = p.get("reset"), p.get("key"), p.get("sha256")
    if reset is not None:
        backref.validate_reset_date(reset)
    if key is not None:
        object_key(reset, key)
    if sha is not None:
        digest(sha)
        if reset is None or key is None or set(p) != {"reset", "key", "sha256"}:
            raise ValueError("manifest detail requires exact reset and key")
    def number(name, default, low, high):
        value = p.get(name, default)
        if not re.fullmatch(r"[0-9]{1,10}", value) or not low <= int(value) <= high:
            raise ValueError("invalid pagination")
        return int(value)
    limit = number("limit", "100", 1, 1000)
    offset = number("offset", "0", 0, 2**31 - 1)
    pin = p.get("catalog_sha256")
    if pin is not None:
        digest(pin)
    if offset and pin is None:
        raise ValueError("subsequent pages require catalog_sha256")
    return reset, key, sha, limit, offset, pin


def load_catalog(root):
    raw = read_public(root, "catalog.json", MAX_CATALOG)
    data = parse(raw)
    if (not isinstance(data, dict) or data.get("schema") != SCHEMA
            or not isinstance(data.get("manifests"), list)):
        raise ValueError("invalid publication catalog")
    entries = {}
    for row in data["manifests"]:
        if not isinstance(row, dict) or set(row) != {"reset", "key", "sha256"}:
            raise ValueError("invalid manifest publication")
        reset, key, sha = row["reset"], row["key"], row["sha256"]
        object_key(reset, key)
        digest(sha)
        identity = (reset, key, sha)
        if identity in entries:
            raise ValueError("duplicate manifest publication")
        entries[identity] = row
    return entries, hashlib.sha256(raw).hexdigest()


def manifest_bytes(root, reset, key, sha):
    raw = read_public(root, sha + ".json", MAX_MANIFEST)
    if hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError("published manifest digest mismatch")
    record = parse(raw)
    canonical, first, last = object_key(reset, key)
    if (not isinstance(record, dict) or record.get("schema") != backref.SCHEMA
            or record.get("network_passphrase") != backref.PASSPHRASE
            or record.get("network_id") != backref.NETWORK_ID
            or record.get("verification_scope") != backref.SCOPE
            or record.get("reset_date") != reset
            or record.get("source_uri") != "s3://aws-public-blockchain/" + canonical
            or record.get("artifact_name") != Path(key).name):
        raise ValueError("manifest identity mismatch")
    bounds = record.get("ledger_range")
    if not isinstance(bounds, dict):
        raise ValueError("invalid ledger range")
    backref.validate_bounds(bounds.get("first"), bounds.get("last"))
    if bounds != {"first": first, "last": last}:
        raise ValueError("manifest bounds mismatch")
    digest(record.get("artifact_sha256"))
    size = record.get("artifact_size_bytes")
    if type(size) is not int or size <= 0:
        raise ValueError("invalid artifact size")
    stamp = record.get("captured_at_utc")
    if not isinstance(stamp, str) or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
            r"(?:\.[0-9]{1,6})?(?:Z|\+00:00)", stamp):
        raise ValueError("invalid capture timestamp")
    if datetime.fromisoformat(stamp.replace("Z", "+00:00")).utcoffset() != timedelta(0):
        raise ValueError("invalid capture timezone")
    return raw


def serve_manifest(handler, query, root):
    try:
        reset, key, sha, limit, offset, pin = parameters(query)
    except (ValueError, UnicodeError):
        handler.respond(400, {"error": "Invalid manifest query"})
        return
    if root is None:
        handler.respond(503, {"error": "Manifest publication is not configured"})
        return
    try:
        entries, catalog_sha = load_catalog(root)
        if sha is not None:
            if (reset, key, sha) not in entries:
                handler.respond(404, {"error": "Manifest not published"})
                return
            raw = manifest_bytes(root, reset, key, sha)
        else:
            if pin is not None and pin != catalog_sha:
                handler.respond(409, {"error": "Manifest catalog changed; restart pagination"})
                return
            matching = [entries[i] for i in sorted(entries)
                        if (reset is None or i[0] == reset)
                        and (key is None or i[1] == key)]
            handler.respond(200, {
                "schema": SCHEMA, "scope": SCOPE, "catalog_sha256": catalog_sha,
                "manifests": matching[offset:offset + limit],
                "next_offset": offset + limit if offset + limit < len(matching) else None,
            })
            return
    except (OSError, ValueError, UnicodeError, RecursionError):
        handler.respond(503, {"error": "Manifest publication unavailable"})
        return
    # Preserve the original serialized bytes, not a reconstructed JSON object.
    handler.send_response(200)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(raw)))
    handler.send_header("ETag", '"' + sha + '"')
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.end_headers()
    if handler.command != "HEAD":
        handler.wfile.write(raw)
