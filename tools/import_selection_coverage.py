"""Compare selectable source ranges against the published imported coverage."""

from base64 import b64encode
from datetime import date
from hashlib import sha256
from html import escape
import json
from pathlib import Path


STYLE = """
.range-status td { padding: .4em; vertical-align: top; }
.range-status th { text-align: left; vertical-align: top; }
.range-status .range-imported { border-inline-start: .35em solid #237a43; }
.range-status .range-available { border-inline-start: .35em solid #1769aa; }
.range-status .range-unavailable { border-inline-start: .35em dashed #aa5520; }
.range-status .range-unknown { border-inline-start: .35em dotted currentColor; }
"""
STYLE_CSP = "'sha256-" + b64encode(sha256(STYLE.encode("utf-8")).digest()).decode("ascii") + "'"
SCHEMA = "stellar-testnet-archive-coverage-v1"
MAX_LEDGER = 2**32 - 1


def valid_reset(value):
    try:
        return date.fromisoformat(value).isoformat() == value
    except (TypeError, ValueError):
        return False


def valid_range(first, last):
    return type(first) is int and type(last) is int and 2 <= first <= last <= MAX_LEDGER


def append_range(ranges, first, last):
    """Coalesce one ordered inclusive interval without expanding ledgers."""
    if ranges and first <= ranges[-1][1] + 1:
        ranges[-1] = (ranges[-1][0], max(last, ranges[-1][1]))
    else:
        ranges.append((first, last))


def merge_ranges(ranges):
    merged = []
    for first, last in sorted(ranges):
        append_range(merged, first, last)
    return merged


def source_ranges(rows):
    """Consume rows ordered by reset and bounds from the same completed scan."""
    result = {}
    for reset, first, last in rows:
        if not valid_reset(reset):
            continue
        if not valid_range(first, last):
            raise ValueError("Invalid source ledger bounds")
        append_range(result.setdefault(reset, []), first, last)
    return result


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate snapshot key")
        result[key] = value
    return result


def read_imported_coverage(path):
    """Return None for unknown coverage, distinct from a valid empty snapshot."""
    if not path:
        return None
    try:
        with Path(path).open(encoding="utf-8") as stream:
            snapshot = json.load(stream, object_pairs_hook=unique_keys)
        if (not isinstance(snapshot, dict) or snapshot.get("schema") != SCHEMA
                or not isinstance(snapshot.get("resets"), list)):
            raise ValueError("Invalid coverage schema")
        result = {}
        for reset in snapshot["resets"]:
            if not isinstance(reset, dict):
                raise ValueError("Invalid reset coverage")
            identity = reset.get("reset_date")
            ranges = reset.get("ranges")
            if (not valid_reset(identity) or identity in result
                    or not isinstance(ranges, list) or not ranges):
                raise ValueError("Invalid reset coverage")
            if any(not isinstance(pair, list) or len(pair) != 2 or not valid_range(*pair)
                   for pair in ranges):
                raise ValueError("Invalid imported bounds")
            result[identity] = merge_ranges(ranges)
        return result
    except (OSError, ValueError, TypeError, RecursionError):
        return None


def difference(ranges, exclusions):
    """Subtract sorted, coalesced inclusive intervals in linear time."""
    result = []
    index = 0
    for first, last in ranges:
        cursor = first
        while index < len(exclusions) and exclusions[index][1] < cursor:
            index += 1
        while index < len(exclusions) and exclusions[index][0] <= last:
            low, high = exclusions[index]
            if low > cursor:
                result.append((cursor, low - 1))
            cursor = max(cursor, high + 1)
            if cursor > last:
                break
            index += 1
        if cursor <= last:
            result.append((cursor, last))
    return result


def classify(listed, imported):
    """Partition the observed selection window; do not infer the reset tail."""
    first, last = listed[0][0], listed[-1][1]
    window = [(first, last)]
    if imported is None:
        return None, listed, difference(window, listed)
    clipped = [(max(first, low), min(last, high)) for low, high in imported
               if low <= last and high >= first]
    return clipped, difference(listed, clipped), difference(window, merge_ranges(listed + clipped))


def format_ranges(ranges):
    if ranges is None:
        return "Unknown"
    return ", ".join(f"{first:,}" if first == last else f"{first:,}–{last:,}"
                     for first, last in ranges) or "None"


def range_status(source, imported_path):
    if not source:
        return "<p>Range status requires a completed inventory with selectable ledger bounds.</p>"
    imported = read_imported_coverage(imported_path)
    if imported is None:
        headings = ("Already imported", "Listed upstream (import status unknown)",
                    "Unlisted upstream (import status unknown)")
        classes = ("range-unknown",) * 3
        message = "Imported coverage is unknown; listed and unlisted ranges cannot establish import status."
    else:
        headings = ("Already imported", "Available (not imported)", "Unavailable")
        classes = ("range-imported", "range-available", "range-unavailable")
        message = ("Imported coverage is from the configured published snapshot, not a live import query. "
                   "Unavailable means neither imported nor listed in the latest completed source scan.")
    rows = []
    for reset, listed in sorted(source.items()):
        ranges = classify(listed, None if imported is None else imported.get(reset, []))
        cells = "".join(f'<td class="{kind}">{format_ranges(value)}</td>'
                        for kind, value in zip(classes, ranges))
        rows.append(f'<tr><th scope="row">{escape(reset)}</th>{cells}</tr>')
    columns = "".join(f'<th scope="col">{heading}</th>' for heading in headings)
    return (
        '<p>' + message + ' Status applies only within each reset’s observed selection bounds; '
        'the unseen reset tail is unknown. Source listing is not a guarantee of retrieval or verification.</p>'
        '<table class="range-status"><caption>Ledger range status for import selection</caption>'
        '<thead><tr><th scope="col">Reset date</th>' + columns + '</tr></thead>'
        '<tbody>' + "".join(rows) + '</tbody></table>'
    )
