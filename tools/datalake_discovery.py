"""Reusable, listing-only Galexie discovery services.

No CLI, persistence, payload downloads, or consensus verification are performed.
The default transport reads the public Testnet bucket; callers can inject an
opener or a page loader. Complete reports fail closed if any page fails.
"""

import datetime as dt
from email.utils import parsedate_to_datetime
from pathlib import Path
import errno
import http.client
import random
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone

import testnet_backref as backref

BUCKET = "https://aws-public-blockchain.s3.amazonaws.com"
PREFIX = "v1.1/stellar/ledgers/testnet/"
NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"
MAX_LIST_BYTES = 8 * 1024 * 1024
RETRY_CODES = {408, 429, 500, 502, 503, 504}
REQUEST_TIMEOUT = 60
MAX_RETRY_DELAY = 60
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
    return urllib.request.build_opener(NoRedirect()).open(req, timeout=REQUEST_TIMEOUT)


def retry_after_seconds(value, now):
    """Parse both HTTP Retry-After forms without shortening server delays."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if re.fullmatch(r"[0-9]+", value):
        # Avoid converting an unbounded integer from an untrusted header.
        digits = value.lstrip("0") or "0"
        return int(digits) if len(digits) <= 2 else MAX_RETRY_DELAY + 1
    try:
        when = parsedate_to_datetime(value)
        if when.tzinfo is None:
            return None
        return max(0, when.timestamp() - now)
    except (ValueError, TypeError, OverflowError, OSError):
        return None


class InterruptedDownload(ValueError):
    """A short response can be retried from byte zero."""


def is_transient_failure(exc):
    """Retry only recognized transport interruptions, never validation errors.

    Unknown failures are not safe to retry automatically. In particular,
    urllib can wrap permanent DNS, TLS, or configuration errors in URLError.
    """
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in RETRY_CODES
    if isinstance(exc, urllib.error.URLError):
        exc = exc.reason
    if isinstance(exc, ssl.SSLError):
        return False
    if isinstance(exc, socket.gaierror):
        return exc.errno == socket.EAI_AGAIN
    if isinstance(exc, (TimeoutError, ConnectionError, http.client.IncompleteRead,
                        http.client.RemoteDisconnected, InterruptedDownload)):
        return True
    return isinstance(exc, OSError) and exc.errno in {
        errno.ENETDOWN, errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ETIMEDOUT,
    }


def retry(operation, attempts=3, sleep=time.sleep, *, clock=time.time):
    if type(attempts) is not int or not 1 <= attempts <= 8:
        raise ValueError("attempts must be between 1 and 8")
    for attempt in range(attempts):
        try:
            return operation()
        except Exception as exc:
            transient = is_transient_failure(exc)
            delay = None
            if isinstance(exc, urllib.error.HTTPError):
                retry_after = exc.headers.get("Retry-After", "") if exc.headers else ""
                exc.close()
                if transient:
                    delay = retry_after_seconds(retry_after, clock())
            if not transient or attempt + 1 == attempts:
                raise
            # Never retry before the server's requested delay.
            if delay is not None and delay > MAX_RETRY_DELAY:
                raise
        sleep(delay if delay is not None else min(2**attempt + random.random(), 30))


LISTED_METADATA = {
    "etag": "ETag",
    "last_modified": "LastModified",
    "storage_class": "StorageClass",
}


def listed_metadata(entry):
    """Validate optional opaque listing observations, including saved snapshots."""
    result = {}
    for field in LISTED_METADATA:
        if field not in entry:
            continue
        value = entry[field]
        if (not isinstance(value, str) or not 1 <= len(value) <= 1024
                or not value.isascii() or not value.isprintable()
                or value.strip() != value):
            raise ValueError(f"invalid listed object metadata: {field}")
        result[field] = value
    return result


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
            headers = getattr(response, "headers", {})
            if getattr(response, "status", 200) != 200 or headers.get("Content-Range"):
                raise ValueError("expected a complete HTTP 200 listing")
            if headers.get("Content-Encoding", "identity").lower() != "identity":
                raise ValueError("unexpected listing content encoding")
            length = headers.get("Content-Length")
            if length is not None:
                if not re.fullmatch(r"[0-9]{1,20}", length) or not 0 < int(length) <= MAX_LIST_BYTES:
                    raise ValueError("invalid listing Content-Length")
                length = int(length)
            body = response.read(MAX_LIST_BYTES + 1)
            if length is not None and len(body) != length:
                if len(body) < length:
                    raise InterruptedDownload("incomplete listing response")
                raise ValueError("listing exceeds declared Content-Length")
            return body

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
                source_key, first, last = object_key(reset, relative)
            except ValueError:
                continue
            size = element.findtext(NS + "Size", "")
            if not re.fullmatch(r"[0-9]{1,20}", size) or int(size) <= 0:
                raise ValueError("invalid listed object size")
            # Both supported Galexie suffixes denote Zstandard; the listing
            # describes the object, not the actual contents of its frame.
            metadata = {}
            for field, tag in LISTED_METADATA.items():
                values = element.findall(NS + tag)
                if len(values) > 1:
                    raise ValueError(f"duplicate listed object metadata: {field}")
                if values:
                    metadata[field] = values[0].text
            entries.append({"key": relative, "source_key": source_key,
                            "first": first, "last": last, "size_bytes": int(size),
                            "compression": "zstd",
                            "compression_suffix": Path(relative).suffix,
                            **listed_metadata(metadata)})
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


def batch_overlaps(entries):
    """Summarize duplicate declared coverage for distinct keys in one reset.

    Sweep inclusive interval boundaries rather than individual ledger numbers.
    Track the farthest-reaching earlier batch to identify every affected key
    without enumerating potentially quadratic numbers of overlapping pairs.
    """
    events = {}
    affected = set()
    farthest = None
    for entry in sorted(entries, key=lambda row: (row["first"], row["last"], row["key"])):
        first, last, key = entry["first"], entry["last"], entry["key"]
        backref.validate_bounds(first, last)
        events[first] = events.get(first, 0) + 1
        events[last + 1] = events.get(last + 1, 0) - 1
        if farthest is not None and first <= farthest["last"]:
            affected.update((key, farthest["key"]))
        if farthest is None or last > farthest["last"]:
            farthest = entry

    depth = 0
    previous = None
    overlaps = []
    for point, delta in sorted(events.items()):
        if not delta:
            continue
        if depth >= 2:
            overlaps.append({"first": previous, "last": point - 1, "batch_count": depth})
        depth += delta
        previous = point

    return {
        "overlapping_batch_keys": sorted(affected),
        "overlapping_batch_count": len(affected),
        "overlap_ranges": overlaps,
        "duplicate_ledger_count": sum(row["last"] - row["first"] + 1 for row in overlaps),
        "redundant_ledger_occurrences": sum(
            (row["last"] - row["first"] + 1) * (row["batch_count"] - 1) for row in overlaps),
    }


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
            **batch_overlaps(entries),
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


def validate_selection(reset, first, last):
    if reset is not None:
        if not isinstance(reset, str) or date.fromisoformat(reset).isoformat() != reset:
            raise ValueError("reset date must be YYYY-MM-DD")
    if first is None and last is None:
        return
    if reset is None:
        raise ValueError("a ledger range requires a reset date")
    if (type(first) is not int or type(last) is not int
            or not 2 <= first <= last <= 2**32 - 1):
        raise ValueError("range must specify both inclusive ledger bounds (2–4294967295)")


def selected_missing_ranges(first, last, ranges):
    """Find uncovered intervals without iterating through individual ledgers."""
    cursor = first
    gaps = []
    for low, high in sorted(ranges):
        if low > cursor:
            gaps.append([cursor, low - 1])
        cursor = max(cursor, high + 1)
    if cursor <= last:
        gaps.append([cursor, last])
    return gaps


def sample_strata(batches, count):
    """Partition by ledger order, then choose the median compressed size in each."""
    ordered = sorted(batches, key=lambda row: (row["first"], row["last"], row["key"]))
    count = min(count, len(ordered))
    for index in range(count):
        group = ordered[index * len(ordered) // count:(index + 1) * len(ordered) // count]
        by_size = sorted(group, key=lambda row: (row["size_bytes"], row["key"]))
        yield group, by_size[len(by_size) // 2]


def scaled_bytes(total, measured, sampled):
    # Integer ceiling preserves precision even for very large archives.
    return (total * measured + sampled - 1) // sampled


def sample_estimate(reset, batches, sample_reader, count, attempts):
    samples = []
    for group, batch in sample_strata(batches, count):
        observed = sample_reader(reset, batch, attempts=attempts)
        compressed = batch["size_bytes"]
        if observed["compressed_bytes"] != compressed:
            raise ValueError("sample compressed size differs from listing")
        for field in ("decoded_bytes", "database_bytes"):
            if type(observed[field]) is not int or observed[field] <= 0:
                raise ValueError("invalid measured sample size: " + field)
        for field in ("transaction_count", "event_count"):
            if type(observed.get(field)) is not int or observed[field] < 0:
                raise ValueError("invalid measured sample count: " + field)
        population = sum(row["size_bytes"] for row in group)
        samples.append({
            **observed, "key": batch["key"], "first": batch["first"], "last": batch["last"],
            "stratum_objects": len(group), "stratum_compressed_bytes": population,
            "estimated_decoded_bytes": scaled_bytes(population, observed["decoded_bytes"], compressed),
            "estimated_database_bytes": scaled_bytes(population, observed["database_bytes"], compressed),
            "estimated_transaction_count": scaled_bytes(population, observed["transaction_count"], compressed),
            "estimated_event_count": scaled_bytes(population, observed["event_count"], compressed),
        })
    return {
        "samples": samples,
        "estimated_decoded_bytes": sum(row["estimated_decoded_bytes"] for row in samples),
        "estimated_database_bytes": sum(row["estimated_database_bytes"] for row in samples),
        "estimated_transaction_count": sum(row["estimated_transaction_count"] for row in samples),
        "estimated_event_count": sum(row["estimated_event_count"] for row in samples),
    }


def estimate(page_reader=list_page, *, attempts=3, reset=None, first=None, last=None,
             sample_reader=None, samples_per_reset=3, retained=None):
    if type(samples_per_reset) is not int or not 1 <= samples_per_reset <= 100:
        raise ValueError("samples per reset must be between 1 and 100")
    validate_selection(reset, first, last)
    started = datetime.now(timezone.utc).isoformat()
    resets = []
    dates = [row["reset_date"] for row in iter_entries(page_loader=page_reader, attempts=attempts)]
    if reset is not None and reset not in dates:
        raise ValueError("reset date was not found in the public listing")
    selected = dates if reset is None else [reset]
    for reset_date in selected:
        count = total = retained_count = retained_bytes = 0
        ranges = []
        batches = []
        for batch in iter_entries(reset_date, page_loader=page_reader, attempts=attempts):
            size = batch["size_bytes"]
            if type(size) is not int or size <= 0:
                raise ValueError("invalid listed object size")
            if first is not None:
                low, high = batch.get("first"), batch.get("last")
                if (type(low) is not int or type(high) is not int
                        or not 2 <= low <= high <= 2**32 - 1):
                    raise ValueError("invalid listed ledger bounds")
                if high < first or low > last:
                    continue
                ranges.append((max(low, first), min(high, last)))
            total += size
            count += 1
            if retained is not None and (reset_date, "v1.1/stellar/ledgers/testnet/"
                    + reset_date + "/" + batch["key"], batch.get("first"),
                    batch.get("last"), size) in retained:
                retained_count += 1
                retained_bytes += size
            if sample_reader is not None:
                batches.append(batch)
        result = {"reset_date": reset_date, "object_count": count,
                  "compressed_bytes": total}
        if retained is not None:
            result.update(retained_object_count=retained_count,
                          retained_compressed_bytes=retained_bytes,
                          incremental_object_count=count - retained_count,
                          incremental_compressed_bytes=total - retained_bytes)
        if first is not None:
            gaps = selected_missing_ranges(first, last, ranges)
            result.update(requested_range={"first": first, "last": last},
                          missing_ranges=gaps,
                          listed_ledger_count=last - first + 1 -
                          sum(high - low + 1 for low, high in gaps))
        if sample_reader is not None:
            result.update(sample_estimate(reset_date, batches, sample_reader, samples_per_reset, attempts))
        resets.append(result)
    report = {
        "started_at_utc": started,
        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
        "resets": sorted(resets, key=lambda row: row["reset_date"]),
        "total_objects": sum(row["object_count"] for row in resets),
        "total_compressed_bytes": sum(row["compressed_bytes"] for row in resets),
        "scope": "Listed compressed Galexie batch objects only; excludes missing history, "
                 "manifests, filesystem overhead, and decoded data. Not an atomic snapshot."
                 + (" Selected ranges count full intersecting objects, not prorated bytes."
                    if first is not None else ""),
    }
    if retained is not None:
        report.update({
            "retention_status": "snapshot",
            "retained_object_count": sum(row["retained_object_count"] for row in resets),
            "retained_compressed_bytes": sum(row["retained_compressed_bytes"] for row in resets),
            "incremental_object_count": sum(row["incremental_object_count"] for row in resets),
            "incremental_compressed_bytes": sum(row["incremental_compressed_bytes"] for row in resets),
            "incremental_scope": "Exact destination snapshot matches only; unmatched objects count in full. "
                                 "Not a live destination or upstream digest check. Sampled database and "
                                 "processing estimates remain gross; retention does not prove database import.",
        })
    if sample_reader is not None:
        report.update({
            "estimated_total_decoded_bytes": sum(row["estimated_decoded_bytes"] for row in resets),
            "estimated_total_database_bytes": sum(row["estimated_database_bytes"] for row in resets),
            "estimated_total_transaction_count": sum(row["estimated_transaction_count"] for row in resets),
            "estimated_total_event_count": sum(row["estimated_event_count"] for row in resets),
            "count_scope": "Processed transactions (including failures) and recorded non-diagnostic events in transaction metadata. Full intersecting objects; overlaps counted again. No reconstruction of absent historical events.",
            "sample_method": "Equal object-count chronological strata per reset; median compressed-size object per stratum; scale measured bytes and counts by stratum compressed bytes.",
            "database_model": "SQLite raw ledger XDR, reset-qualified ledger primary key, and indexed transaction hashes. Independent sample databases include page and schema overhead.",
            "sample_scope": "Estimates cover listed objects only, including overlaps; no missing history, additional indexes, staging, WAL, replicas, or growth. Not statistical confidence bounds.",
        })
    return report


def snapshot_index(snapshot):
    """Validate the snapshot and index by reset and exact relative object key."""
    if (not isinstance(snapshot, dict) or snapshot.get("schema_version") not in (1, 2)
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
                                    last=last, size_bytes=size,
                                    **listed_metadata(entry))
    return result


def utc_timestamp(value):
    if not isinstance(value, str):
        raise ValueError("invalid observation timestamp")
    timestamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if timestamp.utcoffset() != dt.timedelta(0):
        raise ValueError("observation timestamp must be UTC")
    return timestamp


def observation_history(previous, old):
    """Read existing history; never invent timestamps for v1 snapshots."""
    if previous is None or previous["schema_version"] == 1:
        return {identity: {"first_observed_at_utc": None, "last_observed_at_utc": None}
                for identity in old}, None
    scan_time = utc_timestamp(previous.get("observed_at_utc"))
    groups = previous.get("observations")
    if not isinstance(groups, dict):
        raise ValueError("invalid observation history")
    history = {}
    for reset, objects in groups.items():
        backref.validate_reset_date(reset)
        if not isinstance(objects, dict):
            raise ValueError("invalid observation objects")
        for key, record in objects.items():
            object_key(reset, key)
            if not isinstance(record, dict) or set(record) != {
                    "first_observed_at_utc", "last_observed_at_utc"}:
                raise ValueError("invalid observation record")
            first, last = record["first_observed_at_utc"], record["last_observed_at_utc"]
            if first is None and last is None:
                if (reset, key) in old:
                    raise ValueError("visible object lacks observation timestamps")
            else:
                first_time, last_time = utc_timestamp(first), utc_timestamp(last)
                if not first_time <= last_time <= scan_time:
                    raise ValueError("invalid observation chronology")
                if (reset, key) in old and last_time != scan_time:
                    raise ValueError("visible object lacks latest observation")
            history[(reset, key)] = dict(record)
    if not old.keys() <= history.keys():
        raise ValueError("snapshot missing observation history")
    return history, scan_time


def changed_fields(previous, current):
    """Compare only fields observed on both sides; absent metadata is unknown."""
    return [field for field in ("size_bytes", *LISTED_METADATA)
            if field in previous and field in current and previous[field] != current[field]]


def subtract_coverage_ranges(available, comparison):
    """Return the inclusive portions of available ranges not covered by comparison."""
    result = []
    for first, last in available:
        cursor = first
        for low, high in comparison:
            if high < cursor:
                continue
            if low > last:
                break
            if low > cursor:
                result.append([cursor, low - 1])
            cursor = max(cursor, high + 1)
            if cursor > last:
                break
        if cursor <= last:
            result.append([cursor, last])
    return result


def coverage_changes(previous, current):
    """Compare reset-qualified ledger intervals between complete listing snapshots."""
    if previous is None:
        return {
            "baseline_available": False,
            "new_resets": [],
            "missing_resets": [],
            "resets": [],
            "added_ledger_count": 0,
            "removed_ledger_count": 0,
        }

    old_resets = set(previous["resets"])
    new_resets = set(current["resets"])
    added_resets = new_resets - old_resets
    removed_resets = old_resets - new_resets
    changes = []
    for reset in sorted(old_resets | new_resets):
        old_ranges = coverage(
            (row["first"], row["last"])
            for row in previous["resets"].get(reset, [])
        )["ranges"]
        new_ranges = coverage(
            (row["first"], row["last"])
            for row in current["resets"].get(reset, [])
        )["ranges"]
        added = subtract_coverage_ranges(new_ranges, old_ranges)
        removed = subtract_coverage_ranges(old_ranges, new_ranges)
        if reset in added_resets or reset in removed_resets or added or removed:
            changes.append({
                "reset_date": reset,
                "added_ranges": added,
                "removed_ranges": removed,
            })

    count = lambda ranges: sum(last - first + 1 for first, last in ranges)
    return {
        "baseline_available": True,
        "new_resets": sorted(added_resets),
        "missing_resets": sorted(removed_resets),
        "resets": changes,
        "added_ledger_count": sum(count(row["added_ranges"]) for row in changes),
        "removed_ledger_count": sum(count(row["removed_ranges"]) for row in changes),
    }


def discover(previous=None, *, inventory_loader=inventory, clock=lambda: dt.datetime.now(dt.timezone.utc), **options):
    """Scan every reset and page; never infer publication from ledger numbers."""
    old = snapshot_index(previous) if previous is not None else {}
    history, prior_time = observation_history(previous, old)
    report = inventory_loader(**options)
    snapshot = {
        "schema_version": 2,
        "source": SOURCE,
        "resets": {date: row["batches"] for date, row in report["resets"].items()},
    }
    current = snapshot_index(snapshot)
    # A single completion timestamp labels a successful full scan, not the
    # publication or ledger-close time of any individual object.
    observed = clock()
    if not isinstance(observed, dt.datetime) or observed.utcoffset() != dt.timedelta(0):
        raise ValueError("observation clock must return UTC datetime")
    if prior_time is not None and observed < prior_time:
        raise ValueError("observation clock precedes previous scan")
    stamp = observed.isoformat()
    for identity in current:
        first = history.get(identity, {}).get("first_observed_at_utc") or stamp
        history[identity] = {"first_observed_at_utc": first, "last_observed_at_utc": stamp}
    snapshot["observed_at_utc"] = stamp
    snapshot["observations"] = {}
    for (reset, key), record in sorted(history.items()):
        snapshot["observations"].setdefault(reset, {})[key] = record
    changes = []
    for key in sorted(old.keys() & current.keys()):
        fields = changed_fields(old[key], current[key])
        if fields:
            changes.append({"previous": old[key], "current": current[key],
                            "changed_fields": fields})
    return {
        "scope": "Public listing observations only; not downloaded or verified.",
        "initial_scan": previous is None,
        "new_batches": [current[key] for key in sorted(current.keys() - old.keys())],
        "missing_batches": [old[key] for key in sorted(old.keys() - current.keys())],
        "changed_batches": changes,
        "coverage_changes": coverage_changes(previous, snapshot),
        "snapshot": snapshot,
    }


