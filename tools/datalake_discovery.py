"""Reusable, listing-only Galexie discovery services.

No CLI, persistence, payload downloads, or consensus verification are performed.
The default transport reads the public Testnet bucket; callers can inject an
opener or a page loader. Complete reports fail closed if any page fails.
"""

import http.client
import random
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import testnet_backref as backref

BUCKET = "https://aws-public-blockchain.s3.amazonaws.com"
PREFIX = "v1.1/stellar/ledgers/testnet/"
NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"
MAX_LIST_BYTES = 8 * 1024 * 1024
RETRY_CODES = {408, 429, 500, 502, 503, 504}
KEY_PATTERN = re.compile(
    r"(?:(?P<partition>[A-Fa-f0-9]{8}--\d+-\d+)/)?"
    r"(?P<batch>[A-Fa-f0-9]{8})--(?P<first>\d+)(?:-(?P<last>\d+))?\.xdr\.zst(?:d)?\Z"
)


SOURCE = BUCKET + "/" + PREFIX


def object_key(reset, relative):
    backref.validate_reset_date(reset)
    if not isinstance(relative, str) or len(relative) > 128 or not relative.isascii():
        raise ValueError("invalid Galexie key length or encoding")
    match = KEY_PATTERN.fullmatch(relative)
    if not match:
        raise ValueError("expected a relative Galexie batch key, optionally including its partition")
    first = int(match["first"])
    last = int(match["last"] or first)
    backref.validate_bounds(first, last)
    if match["first"] != str(first) or (match["last"] and match["last"] != str(last)):
        raise ValueError("noncanonical ledger sequence")
    if int(match["batch"], 16) != 2**32 - 1 - first:
        raise ValueError("batch reverse-sequence prefix mismatch")
    if match["partition"]:
        hexpart, bounds = match["partition"].split("--")
        low, high = map(int, bounds.split("-"))
        if not 0 <= low <= first <= last <= high <= 2**32 - 1:
            raise ValueError("batch lies outside its partition")
        if int(hexpart, 16) != 2**32 - 1 - low:
            raise ValueError("partition reverse-sequence prefix mismatch")
    return PREFIX + reset + "/" + relative, first, last


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(url):
    # The public bucket is fixed; never follow redirects to another host.
    req = urllib.request.Request(url, headers={"Accept-Encoding": "identity",
                                               "User-Agent": "stellar-testnet-archive/1"})
    return urllib.request.build_opener(NoRedirect()).open(req, timeout=60)


def retry(operation, attempts=3, sleep=time.sleep):
    if type(attempts) is not int or not 1 <= attempts <= 8:
        raise ValueError("attempts must be between 1 and 8")
    for attempt in range(attempts):
        try:
            return operation()
        except urllib.error.HTTPError as exc:
            transient = exc.code in RETRY_CODES
            retry_after = exc.headers.get("Retry-After", "") if exc.headers else ""
            exc.close()
            if not transient or attempt + 1 == attempts:
                raise
            delay = min(int(retry_after), 60) if retry_after.isascii() and retry_after.isdecimal() and len(retry_after) <= 4 else None
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, ssl.SSLError) or attempt + 1 == attempts:
                raise
            delay = None
        except (TimeoutError, ConnectionError, http.client.IncompleteRead, InterruptedDownload):
            if attempt + 1 == attempts:
                raise
            delay = None
        sleep(delay if delay is not None else min(2**attempt + random.random(), 30))


class InterruptedDownload(ValueError):
    """A short response can be retried from byte zero."""


def list_page(reset=None, token=None, limit=100, opener=request, attempts=3, sleep=time.sleep):
    if not 1 <= limit <= 1000:
        raise ValueError("listing limit must be between 1 and 1000")
    if reset is not None:
        backref.validate_reset_date(reset)
    prefix = PREFIX + (reset + "/" if reset else "")
    params = {"list-type": "2", "prefix": prefix, "max-keys": str(limit)}
    if reset is None:
        params["delimiter"] = "/"
    if token:
        if not isinstance(token, str) or len(token) > 8192:
            raise ValueError("invalid continuation token")
        params["continuation-token"] = token

    def load():
        with opener(BUCKET + "/?" + urllib.parse.urlencode(params)) as response:
            return response.read(MAX_LIST_BYTES + 1)

    raw = retry(load, attempts, sleep)
    if len(raw) > MAX_LIST_BYTES:
        raise ValueError("S3 listing exceeds size limit")
    # S3 listings are UTF-8 and require neither DTDs nor entities.
    text = raw.decode("utf-8")
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise ValueError("unexpected XML declaration")
    root = ET.fromstring(text)
    if root.tag != NS + "ListBucketResult":
        raise ValueError("unexpected S3 listing response")
    entries = []
    if reset is None:
        for element in root.findall(NS + "CommonPrefixes"):
            value = element.findtext(NS + "Prefix", "")
            if value.startswith(prefix) and value.endswith("/"):
                date = value[len(prefix):-1]
                try:
                    backref.validate_reset_date(date)
                except ValueError:
                    continue
                entries.append({"reset_date": date})
    else:
        for element in root.findall(NS + "Contents"):
            value = element.findtext(NS + "Key", "")
            if not value.startswith(prefix):
                continue
            relative = value[len(prefix):]
            try:
                _, first, last = object_key(reset, relative)
            except ValueError:
                continue
            size = element.findtext(NS + "Size", "")
            if not re.fullmatch(r"[0-9]{1,20}", size) or int(size) <= 0:
                raise ValueError("invalid listed object size")
            entries.append({"key": relative, "first": first, "last": last,
                            "size_bytes": int(size)})
    next_token = root.findtext(NS + "NextContinuationToken") or None
    truncated = root.findtext(NS + "IsTruncated")
    if truncated == "true" and not next_token:
        raise ValueError("truncated listing lacks continuation token")
    if truncated not in (None, "true", "false") or (truncated == "false" and next_token):
        raise ValueError("inconsistent listing pagination")
    if next_token and next_token == token:
        raise ValueError("listing repeated its continuation token")
    identities = [entry.get("key", entry.get("reset_date")) for entry in entries]
    if len(identities) != len(set(identities)):
        raise ValueError("listing contains duplicate entries")
    return {"reset_date": reset, "entries": entries, "next_token": next_token}


def iter_entries(reset=None, *, limit=1000, page_loader=list_page, attempts=3):
    """Stream validated listing pages, rejecting duplicate identities or token cycles.

    Consumers must exhaust the iterator before publishing a complete report.
    A page loader can be injected for backend integration or offline tests.
    """
    token = None
    tokens = set()
    seen = set()
    identity = "reset_date" if reset is None else "key"
    while True:
        page = page_loader(reset, token, limit, attempts=attempts)
        for entry in page["entries"]:
            value = entry[identity]
            if value in seen:
                raise ValueError(f"duplicate listed {identity}: {value}")
            seen.add(value)
            yield entry
        token = page["next_token"]
        if token is None:
            return
        if not isinstance(token, str) or not token or token in tokens:
            raise ValueError("invalid or repeated listing continuation token")
        tokens.add(token)


def all_entries(reset=None, *, limit=1000, opener=request, attempts=3, sleep=time.sleep):
    """Exhaust the listing before returning, refusing partial results."""
    def loader(date, token, size, *, attempts):
        return list_page(date, token, size, opener=opener, attempts=attempts, sleep=sleep)

    return list(iter_entries(reset, limit=limit, page_loader=loader, attempts=attempts))


def coverage(ranges):
    """Merge declared intervals and report only internal gaps, not missing endpoints."""
    merged = []
    for first, last in sorted(ranges):
        if merged and first <= merged[-1][1] + 1:
            merged[-1][1] = max(last, merged[-1][1])
        else:
            merged.append([first, last])
    return {"ranges": merged, "internal_gaps": [
        [left[1] + 1, right[0] - 1] for left, right in zip(merged, merged[1:])
    ], "recorded_ledger_count": sum(last - first + 1 for first, last in merged)}


def list_resets(limit=1000, opener=request, attempts=3, sleep=time.sleep):
    """Enumerate all public reset prefixes, or fail without a partial report."""
    entries = all_entries(limit=limit, opener=opener, attempts=attempts, sleep=sleep)
    return {"reset_date": None, "entries": sorted(
        entries, key=lambda entry: entry["reset_date"]
    ), "next_token": None}


def inventory(reset=None, *, limit=1000, opener=request, attempts=3, sleep=time.sleep):
    """Inventory public batch keys, without downloading or decoding payloads."""
    options = dict(limit=limit, opener=opener, attempts=attempts, sleep=sleep)
    dates = ([backref.validate_reset_date(reset)] if reset is not None else
             sorted(entry["reset_date"] for entry in all_entries(**options)))
    resets = {}
    for date in dates:
        entries = sorted(all_entries(date, **options),
                         key=lambda entry: (entry["first"], entry["last"], entry["key"]))
        summary = coverage((entry["first"], entry["last"]) for entry in entries)
        ranges = summary["ranges"]
        first = ranges[0][0] if ranges else None
        last = ranges[-1][1] if ranges else None
        # Ledger 2 is the first exportable ledger; no terminal ledger is inferred.
        expected = last - 1 if last is not None else None
        resets[date] = {
            "batches": entries,
            "batch_count": len(entries),
            "size_bytes": sum(entry["size_bytes"] for entry in entries),
            **summary,
            "first_available_ledger": first,
            "last_available_ledger": last,
            "leading_gap": [2, first - 1] if first is not None and first > 2 else None,
            "expected_ledgers_through_last_available": expected,
            "coverage_fraction_through_last_available": (
                summary["recorded_ledger_count"] / expected if expected is not None else None),
        }
    return {
        "scope": "Listed object-key ranges only; not decoded or consensus-verified. "
                 "Coverage ends at the last listed ledger, not the actual end of a reset.",
        "source": BUCKET + "/" + PREFIX,
        "resets": resets,
    }


def missing_ranges(ranges, expected_last=None):
    """Find missing inclusive intervals from ledger 2 through the known end.

    Without an independently supplied end, the highest listed ledger is only
    an observed upper bound, not proof of the end of a reset.
    """
    if expected_last is not None:
        backref.validate_bounds(2, expected_last)
    bounds = []
    for first, last in ranges:
        backref.validate_bounds(first, last)
        bounds.append((first, last))
    merged = coverage(bounds)
    observed = merged["ranges"]
    observed_last = observed[-1][1] if observed else None
    if expected_last is not None and observed_last is not None and observed_last > expected_last:
        raise ValueError("listed ledger exceeds expected last ledger")
    end = expected_last if expected_last is not None else observed_last
    missing = []
    cursor = 2
    for first, last in observed:
        if cursor < first:
            missing.append([cursor, first - 1])
        cursor = last + 1
    if end is not None and cursor <= end:
        missing.append([cursor, end])
    return {
        "listed_ranges": observed,
        "observed_last": observed_last,
        "expected_last": expected_last,
        "assessed_through": end,
        "missing_ranges": missing,
        "missing_ledger_count": sum(last - first + 1 for first, last in missing),
        "tail_unknown": expected_last is None,
    }


def discover_gaps(reset=None, *, expected_last=None, page_size=1000, attempts=3,
                  page_loader=list_page):
    if reset is not None:
        backref.validate_reset_date(reset)
    if expected_last is not None:
        if reset is None:
            raise ValueError("an expected last ledger requires a specific reset")
        backref.validate_bounds(2, expected_last)
    options = dict(limit=page_size, attempts=attempts, page_loader=page_loader)
    resets = [reset] if reset is not None else sorted(
        entry["reset_date"] for entry in iter_entries(None, **options))
    reports = {}
    for date in resets:
        reports[date] = missing_ranges(
            ((entry["first"], entry["last"]) for entry in iter_entries(date, **options)),
            expected_last)
    return {
        "scope": "Public Galexie object-key listings only; not decoded or consensus-verified. "
                 "Missing ranges are unlisted within assessed bounds, not proof of irrecoverability.",
        "resets": reports,
    }


def estimate(page_reader=list_page, *, attempts=3):
    started = datetime.now(timezone.utc).isoformat()
    resets = []
    for row in iter_entries(page_loader=page_reader, attempts=attempts):
        reset = row["reset_date"]
        count = total = 0
        for batch in iter_entries(reset, page_loader=page_reader, attempts=attempts):
            size = batch["size_bytes"]
            if type(size) is not int or size <= 0:
                raise ValueError("invalid listed object size")
            total += size
            count += 1
        resets.append({"reset_date": reset, "object_count": count,
                       "compressed_bytes": total})
    return {
        "started_at_utc": started,
        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
        "resets": sorted(resets, key=lambda row: row["reset_date"]),
        "total_objects": sum(row["object_count"] for row in resets),
        "total_compressed_bytes": sum(row["compressed_bytes"] for row in resets),
        "scope": "Listed compressed Galexie batch objects only; excludes missing history, "
                 "manifests, filesystem overhead, and decoded data. Not an atomic snapshot.",
    }


def snapshot_index(snapshot):
    """Validate the snapshot and index by reset and exact relative object key."""
    if (not isinstance(snapshot, dict) or snapshot.get("schema_version") != 1
            or snapshot.get("source") != SOURCE
            or not isinstance(snapshot.get("resets"), dict)):
        raise ValueError("invalid discovery snapshot")
    result = {}
    for reset, entries in snapshot["resets"].items():
        backref.validate_reset_date(reset)
        if not isinstance(entries, list):
            raise ValueError("invalid snapshot batch list")
        for entry in entries:
            if not isinstance(entry, dict):
                raise ValueError("invalid snapshot batch")
            key = entry.get("key")
            _, first, last = object_key(reset, key)
            size = entry.get("size_bytes")
            if (type(size) is not int or size <= 0
                    or type(entry.get("first")) is not int
                    or type(entry.get("last")) is not int
                    or (entry["first"], entry["last"]) != (first, last)):
                raise ValueError("invalid snapshot batch metadata")
            identity = (reset, key)
            if identity in result:
                raise ValueError("duplicate snapshot batch")
            result[identity] = dict(reset_date=reset, key=key, first=first,
                                    last=last, size_bytes=size)
    return result


def discover(previous=None, *, inventory_loader=inventory, **options):
    """Scan every reset and page; never infer publication from ledger numbers."""
    old = snapshot_index(previous) if previous is not None else {}
    report = inventory_loader(**options)
    snapshot = {
        "schema_version": 1,
        "source": SOURCE,
        "resets": {date: row["batches"] for date, row in report["resets"].items()},
    }
    current = snapshot_index(snapshot)
    return {
        "scope": "Public listing observations only; not downloaded or verified.",
        "initial_scan": previous is None,
        "new_batches": [current[key] for key in sorted(current.keys() - old.keys())],
        "missing_batches": [old[key] for key in sorted(old.keys() - current.keys())],
        "changed_batches": [
            {"previous": old[key], "current": current[key]}
            for key in sorted(old.keys() & current.keys()) if old[key] != current[key]
        ],
        "snapshot": snapshot,
    }


