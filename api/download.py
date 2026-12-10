"""Permanent Testnet download redirects to independently published retained bytes."""

from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import quote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tools
from datalake_discovery import object_key
from public_security_headers import PublicSecurityHeaders
from public_query import parse_query
from download_budget import DownloadBudget, WINDOW_SECONDS

SCHEMA = "stellar-testnet-public-downloads-v1"
CATALOG = Path(__file__).resolve().parents[1] / "web" / "public-downloads.json"
SHA256 = re.compile(r"[a-f0-9]{64}\Z")
MAX_CATALOG = 2 * 1024 * 1024
DOWNLOAD_BUDGET = DownloadBudget()


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate publication catalog field")
        result[key] = value
    return result


def _catalog(path):
    if not path.is_file():
        raise RuntimeError("Publication catalog is not deployed")
    if path.stat().st_size > MAX_CATALOG:
        raise ValueError("Publication catalog exceeds size limit")
    with path.open("r", encoding="utf-8") as source:
        data = json.load(source, object_pairs_hook=_pairs)
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise ValueError("Invalid publication catalog")
    if not isinstance(data.get("objects"), list) or len(data["objects"]) > 5000:
        raise ValueError("Invalid publication catalog entries")
    return data["objects"]


def resolve_download(query, entries, origin):
    """Resolve only uniquely published, digest-verified retained Testnet exports."""
    params = parse_query(query, keep_blank_values=True, strict_parsing=True, max_num_fields=3)
    if set(params) != {"reset", "key"} or any(len(v) != 1 for v in params.values()):
        raise ValueError("Expected exactly one reset and key")
    reset, key = params["reset"][0], params["key"][0]
    object_key(reset, key)

    if not isinstance(origin, str):
        raise RuntimeError("Retained publication origin not configured")
    parsed = urlsplit(origin)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.query or parsed.fragment
            or parsed.path not in ("", "/") or parsed.port not in (None, 443)
            or parsed.hostname in ("aws-public-blockchain.s3.amazonaws.com", "localhost")
            or parsed.hostname.endswith(".localhost")):
        raise RuntimeError("Invalid public retained archive origin")

    matches = [item for item in entries if isinstance(item, dict)
               and item.get("reset") == reset and item.get("key") == key]
    if not matches:
        raise FileNotFoundError("No published retained object")
    if len(matches) != 1:
        raise RuntimeError("Ambiguous retained object publication")
    item = matches[0]
    if (item.get("verified") is not True
            or not isinstance(item.get("sha256"), str)
            or not SHA256.fullmatch(item["sha256"])
            or type(item.get("size_bytes")) is not int or item["size_bytes"] <= 0):
        raise RuntimeError("Retained object has no verified publication record")
    return parsed.scheme + "://" + parsed.netloc + "/" + quote(reset) + "/" + quote(key, safe="/")


def handle_download(query, *, path=CATALOG, origin=None):
    """Return (status, headers, body) without contacting upstream or reading secrets."""
    if not DOWNLOAD_BUDGET.allow_request():
        return 429, {"Cache-Control": "no-store",
                     "Retry-After": str(WINDOW_SECONDS)}, b"Download temporarily limited\n"
    try:
        params = parse_query(query, keep_blank_values=True, strict_parsing=True, max_num_fields=3)
        if set(params) != {"reset", "key"} or any(len(v) != 1 for v in params.values()):
            raise ValueError("Invalid parameters")
        object_key(params["reset"][0], params["key"][0])
    except (ValueError, OverflowError):
        return 400, {"Cache-Control": "no-store"}, b"Invalid download reference\n"
    try:
        target = resolve_download(query, _catalog(Path(path)), origin)
    except FileNotFoundError:
        return 404, {"Cache-Control": "no-store"}, b"Retained object is not published\n"
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError):
        return 503, {"Cache-Control": "no-store"}, b"Retained archive is unavailable\n"
    return 307, {"Cache-Control": "no-store", "Location": target,
                 "Referrer-Policy": "no-referrer"}, b""


class handler(PublicSecurityHeaders, BaseHTTPRequestHandler):
    def do_GET(self):
        query = urlsplit(self.path).query
        status, headers, body = handle_download(
            query, origin=os.environ.get("ARCHIVE_PUBLIC_DOWNLOAD_ORIGIN"))
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self):
        query = urlsplit(self.path).query
        status, headers, body = handle_download(
            query, origin=os.environ.get("ARCHIVE_PUBLIC_DOWNLOAD_ORIGIN"))
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
