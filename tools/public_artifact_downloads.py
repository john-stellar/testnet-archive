"""Read-only, digest-checked downloads of explicitly published Testnet batches.

The publication catalog is an operator-controlled allowlist, not a source
inventory. No private ingestion location or upstream fallback is exposed.
"""

from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import tempfile
from public_query import parse_query

from datalake_discovery import object_key
from download_budget import DownloadBudget, WINDOW_SECONDS
from object_storage import LocalObjectStorage

ROUTE = "/api/v1/artifacts/download"
SCHEMA = "stellar-testnet-public-downloads-v1"
MAX_CATALOG_BYTES = 2 * 1024 * 1024
MAX_ARTIFACT_BYTES = 1024 * 1024 * 1024
CHUNK = 1024 * 1024
HEX = re.compile(r"[a-f0-9]{64}\Z")
RANGE = re.compile(r"bytes=([0-9]*)-([0-9]*)\Z")
DOWNLOAD_BUDGET = DownloadBudget()


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate publication field")
        result[key] = value
    return result


def publication(path, reset, key):
    """Look up one explicitly verified, immutable, public object identity."""
    path = Path(path)
    if not path.is_file():
        raise RuntimeError("Publication catalog is unavailable")
    if path.stat().st_size > MAX_CATALOG_BYTES:
        raise ValueError("Publication catalog too large")
    with path.open("r", encoding="utf-8") as stream:
        catalog = json.load(stream, object_pairs_hook=unique_keys)
    if (not isinstance(catalog, dict) or catalog.get("schema") != SCHEMA
            or not isinstance(catalog.get("objects"), list)
            or len(catalog["objects"]) > 5000):
        raise ValueError("Invalid publication catalog")
    matches = [item for item in catalog["objects"] if isinstance(item, dict)
               and item.get("reset") == reset and item.get("key") == key]
    if not matches:
        raise FileNotFoundError("Artifact is not published")
    if len(matches) != 1:
        raise ValueError("Ambiguous artifact publication")
    item = matches[0]
    if (item.get("verified") is not True or
            not isinstance(item.get("sha256"), str) or
            not HEX.fullmatch(item["sha256"]) or
            type(item.get("size_bytes")) is not int or
            not 0 < item["size_bytes"] <= MAX_ARTIFACT_BYTES):
        raise ValueError("Invalid verified publication")
    return item


def parameters(query):
    params = parse_query(query, keep_blank_values=True, strict_parsing=True,
                      max_num_fields=2, errors="strict") if query else {}
    if set(params) != {"reset", "key"} or any(len(v) != 1 for v in params.values()):
        raise ValueError("Expected reset and key exactly once")
    reset, key = params["reset"][0], params["key"][0]
    object_key(reset, key)
    return reset, key


def byte_range(header, length):
    if header is None:
        return 0, length - 1, False
    match = RANGE.fullmatch(header)
    if not match or (not match[1] and not match[2]):
        raise ValueError("Invalid byte range")
    if match[1]:
        start = int(match[1])
        end = min(int(match[2]), length - 1) if match[2] else length - 1
    else:
        suffix = int(match[2])
        if suffix == 0:
            raise ValueError("Empty byte range")
        start, end = max(0, length - suffix), length - 1
    if start >= length or start > end:
        raise ValueError("Unsatisfiable byte range")
    return start, end, True


def _respond(handler, status, body, *, headers=None):
    handler.send_response(status)
    handler.send_header("Content-Type", "text/plain; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    for name, value in (headers or {}).items():
        handler.send_header(name, value)
    handler.end_headers()
    if handler.command != "HEAD":
        handler.wfile.write(body)


def serve_artifact(handler, query, catalog_path, published_root):
    """Bound admission and hold a slot until verification and delivery finish."""
    if not DOWNLOAD_BUDGET.allow_request() or not DOWNLOAD_BUDGET.acquire():
        _limited(handler)
        return
    try:
        _serve_artifact(handler, query, catalog_path, published_root)
    finally:
        DOWNLOAD_BUDGET.release()


def _limited(handler):
    _respond(handler, 429, b"Download temporarily limited\n",
             headers={"Retry-After": str(WINDOW_SECONDS)})


def _serve_artifact(handler, query, catalog_path, published_root):
    try:
        reset, key = parameters(query)
    except (ValueError, UnicodeError, OverflowError):
        _respond(handler, 400, b"Invalid artifact reference\n")
        return
    if catalog_path is None or published_root is None:
        _respond(handler, 503, b"Public artifact storage is not configured\n")
        return
    try:
        item = publication(catalog_path, reset, key)
    except FileNotFoundError:
        _respond(handler, 404, b"Artifact is not published\n")
        return
    except (OSError, ValueError, TypeError, UnicodeError, RuntimeError):
        _respond(handler, 503, b"Publication catalog unavailable\n")
        return
    # The trusted publication root contains only publicly released objects.
    # Never resolve storage through an upstream URL or private ingestion catalog.
    try:
        storage = LocalObjectStorage(published_root)
        storage_key = reset + "/" + key
        info = storage.head(storage_key)
        if info.size_bytes != item["size_bytes"]:
            raise ValueError("Published artifact size differs")
        start, end, partial = byte_range(handler.headers.get("Range"), info.size_bytes)
    except ValueError as exc:
        if str(exc) in ("Invalid byte range", "Empty byte range",
                        "Unsatisfiable byte range"):
            _respond(handler, 416, b"Invalid artifact byte range\n",
                     headers={"Content-Range": "bytes */" + str(item["size_bytes"])})
            return
        _respond(handler, 503, b"Public artifact unavailable\n")
        return
    except (OSError, TypeError):
        _respond(handler, 503, b"Public artifact unavailable\n")
        return

    if not DOWNLOAD_BUDGET.reserve_bytes(item["size_bytes"]):
        _limited(handler)
        return

    # Hash before transmitting anything. Snapshot the exact verified stream
    # so later filesystem mutations cannot alter the sent bytes.
    headers_sent = False
    try:
        with closing(tempfile.SpooledTemporaryFile(max_size=8 * CHUNK)) as staged:
            digest = hashlib.sha256()
            length = 0
            with storage.open(storage_key) as source:
                while True:
                    block = source.read(CHUNK)
                    if not isinstance(block, bytes) or len(block) > CHUNK:
                        raise ValueError("Invalid object stream")
                    if not block:
                        break
                    length += len(block)
                    if length > item["size_bytes"]:
                        raise ValueError("Object grew during read")
                    digest.update(block)
                    staged.write(block)
            if length != item["size_bytes"] or digest.hexdigest() != item["sha256"]:
                raise ValueError("Published artifact digest differs")
            size = end - start + 1
            handler.send_response(206 if partial else 200)
            handler.send_header("Content-Type", "application/zstd")
            handler.send_header("Content-Length", str(size))
            handler.send_header("Cache-Control", "no-store")
            handler.send_header("X-Content-Type-Options", "nosniff")
            handler.send_header("Accept-Ranges", "bytes")
            handler.send_header("ETag", '"sha256-' + item["sha256"] + '"')
            handler.send_header("Content-Disposition",
                                'attachment; filename="' + key.rsplit("/", 1)[-1] + '"')
            if partial:
                handler.send_header("Content-Range",
                                    f"bytes {start}-{end}/{length}")
            handler.end_headers()
            headers_sent = True
            if handler.command != "HEAD":
                staged.seek(start)
                remaining = size
                while remaining:
                    block = staged.read(min(CHUNK, remaining))
                    if not block:
                        raise OSError("Staged artifact truncated")
                    handler.wfile.write(block)
                    remaining -= len(block)
    except (OSError, ValueError, TypeError):
        # Never report an unverified object as a successful transfer.
        if headers_sent:
            handler.close_connection = True
        else:
            _respond(handler, 503, b"Public artifact unavailable\n")
