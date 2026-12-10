"""Download representations for successful public API queries."""

import csv
import json
from urllib.parse import parse_qsl, urlencode

from public_query import validate_query_encoding

MAX_RESPONSE_BYTES = 8 * 1024 * 1024


class ResponseTooLarge(ValueError):
    """The complete encoded representation exceeds the public response ceiling."""


class BoundedWriter:
    def __init__(self, max_bytes):
        self.max_bytes = max_bytes
        self.buffer = bytearray()

    def write(self, value):
        chunk = value.encode("utf-8")
        if len(chunk) > self.max_bytes - len(self.buffer):
            raise ResponseTooLarge()
        self.buffer.extend(chunk)
        return len(value)

    def getvalue(self):
        return bytes(self.buffer)


def encode_json(payload, max_bytes=MAX_RESPONSE_BYTES):
    output = BoundedWriter(max_bytes)
    for chunk in json.JSONEncoder(separators=(",", ":")).iterencode(payload):
        output.write(chunk)
    return output.getvalue()


OBJECT_FIELDS = (
    "reset_date", "object_key", "relative_key", "first_ledger", "last_ledger",
    "size_bytes", "compression", "first_seen_at", "last_seen_at",
    "listed_in_latest_scan", "record_id",
)
RESET_FIELDS = (
    "reset_date", "first_seen_at", "last_seen_at", "last_checked_at",
    "upstream_visible", "batch_count", "size_bytes",
    "first_available_ledger", "last_available_ledger",
)
COVERAGE_FIELDS = (
    "reset_date", "listed_object_count", "listed_compressed_bytes",
    "source_ranges", "source_ledger_count", "source_missing_ranges",
    "source_assessed_through", "source_tail_unknown", "imported_state",
    "imported_ranges", "imported_ledger_count", "unimported_source_ranges",
)
INVENTORY_METADATA = ("source", "scope", "scan_id", "observed_at")
RESET_METADATA = (
    "schema", "source", "scope", "source_scan_id", "source_observed_at",
)


def split_export_query(query):
    """Remove only the representation selector; leave query validation intact."""
    validate_query_encoding(query)
    # Python 3.10 rejects an empty query with strict parsing enabled.
    if not query:
        return query, None
    pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True,
                      max_num_fields=8, errors="strict")
    formats = [value for key, value in pairs if key == "format"]
    if not formats:
        return query, None
    if len(formats) != 1 or formats[0] not in ("json", "csv"):
        raise ValueError("invalid export format")
    return urlencode([(key, value) for key, value in pairs if key != "format"]), formats[0]


def csv_cell(value):
    if value is None:
        return ""
    if isinstance(value, (list, dict, bool)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        # Treat potentially executable spreadsheet formulas as literal text.
        return "'" + value
    if isinstance(value, str) and value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def export_response(path, payload, format_name, *, max_bytes=MAX_RESPONSE_BYTES):
    """Return bytes, content type, and download headers for one query result."""
    resource = path.split("/")[3]
    filename = "testnet-" + resource + "." + format_name
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    if format_name == "json":
        return (encode_json(payload, max_bytes),
                "application/json; charset=utf-8", headers)
    if resource == "source-inventory":
        metadata_fields, fields = INVENTORY_METADATA, OBJECT_FIELDS
        items = payload["objects"]
        for key, header in (("next_cursor", "X-Archive-Next-Cursor"),
                            ("next_offset", "X-Archive-Next-Offset")):
            if payload.get(key) is not None:
                headers[header] = str(payload[key])
    else:
        metadata_fields = RESET_METADATA
        fields = RESET_FIELDS if resource == "resets" else COVERAGE_FIELDS
        items = payload["resets"] if "resets" in payload else [payload["reset"]]
        if payload.get("next_cursor") is not None:
            headers["X-Archive-Next-Cursor"] = str(payload["next_cursor"])
    scan = payload.get("scan_id", payload.get("source_scan_id"))
    headers["X-Archive-Scan-Id"] = str(scan)
    output = BoundedWriter(max_bytes)
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow(metadata_fields + fields)
    metadata = [csv_cell(payload.get(key)) for key in metadata_fields]
    for item in items:
        writer.writerow(metadata + [csv_cell(item.get(key)) for key in fields])
    return output.getvalue(), "text/csv; charset=utf-8", headers
