#!/usr/bin/env python3
"""Discover, collect, and audit reset-specific public Stellar Testnet backups."""

import argparse
import hashlib
import json
import re
import shutil
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import testnet_backref as backref

BUCKET = "https://aws-public-blockchain.s3.amazonaws.com"
PREFIX = "v1.1/stellar/ledgers/testnet/"
NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"
MAX_LIST_BYTES = 8 * 1024 * 1024
KEY_PATTERN = re.compile(
    r"(?:(?P<partition>[A-Fa-f0-9]{8}--\d+-\d+)/)?"
    r"(?P<batch>[A-Fa-f0-9]{8})--(?P<first>\d+)(?:-(?P<last>\d+))?\.xdr\.zst(?:d)?\Z"
)


def object_key(reset, relative):
    backref.validate_reset_date(reset)
    match = KEY_PATTERN.fullmatch(relative)
    if not match:
        raise ValueError("expected a relative Galexie batch key, optionally including its partition")
    first = int(match["first"])
    last = int(match["last"] or first)
    backref.validate_bounds(first, last)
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
    return urllib.request.build_opener(NoRedirect()).open(url, timeout=60)


def list_page(reset=None, token=None, limit=100, opener=request):
    if not 1 <= limit <= 1000:
        raise ValueError("listing limit must be between 1 and 1000")
    if reset is not None:
        backref.validate_reset_date(reset)
    prefix = PREFIX + (reset + "/" if reset else "")
    params = {"list-type": "2", "prefix": prefix, "max-keys": str(limit)}
    if reset is None:
        params["delimiter"] = "/"
    if token:
        params["continuation-token"] = token
    with opener(BUCKET + "/?" + urllib.parse.urlencode(params)) as response:
        raw = response.read(MAX_LIST_BYTES + 1)
    if len(raw) > MAX_LIST_BYTES:
        raise ValueError("S3 listing exceeds size limit")
    root = ET.fromstring(raw)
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
            entries.append({"key": relative, "first": first, "last": last,
                            "size_bytes": int(element.findtext(NS + "Size", "0"))})
    next_token = root.findtext(NS + "NextContinuationToken")
    if root.findtext(NS + "IsTruncated") == "true" and not next_token:
        raise ValueError("truncated listing lacks continuation token")
    return {"reset_date": reset, "entries": entries, "next_token": next_token}


def collect(reset, relative, root, max_bytes, opener=request):
    key, first, last = object_key(reset, relative)
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError("download limit must be positive")
    folder = Path(root) / reset / Path(relative).parent / (Path(relative).name + ".backup")
    folder.parent.mkdir(parents=True, exist_ok=True)
    folder.mkdir()  # Never overwrite a previously collected backup.
    artifact = folder / Path(relative).name
    try:
        url = BUCKET + "/" + urllib.parse.quote(key, safe="/")
        with opener(url) as response, artifact.open("xb") as destination:
            headers = response.headers
            length = headers.get("Content-Length")
            if length is not None and not 0 <= int(length) <= max_bytes:
                raise ValueError("object exceeds download limit")
            for name, expected in (("start-ledger", str(first)), ("end-ledger", str(last)),
                                   ("network-passphrase", backref.PASSPHRASE)):
                actual = headers.get("x-amz-meta-" + name)
                if actual is not None and actual != expected:
                    raise ValueError("source metadata mismatch: " + name)
            total = 0
            for chunk in iter(lambda: response.read(1024 * 1024), b""):
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError("object exceeds download limit")
                destination.write(chunk)
            if total == 0 or (length is not None and total != int(length)):
                raise ValueError("empty or incomplete download")
        manifest = backref.make_manifest(artifact, reset, "s3://aws-public-blockchain/" + key, first, last)
        raw = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
        manifest_path = folder / (artifact.name + ".backref.json")
        with manifest_path.open("xb") as destination:
            destination.write(raw)
        return {"artifact": str(artifact), "manifest": str(manifest_path),
                "artifact_sha256": manifest["artifact_sha256"],
                "manifest_sha256": hashlib.sha256(raw).hexdigest(),
                "scope": "Downloaded bytes; ranges from object key, not decoded XDR."}
    except BaseException:
        shutil.rmtree(folder)
        raise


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


def audit(root):
    root = Path(root)
    if not root.is_dir():
        raise ValueError("archive directory does not exist")
    results = []
    by_reset = {}
    for path in sorted(root.rglob("*.backref.json")):
        row = {"manifest": str(path.relative_to(root)), "status": "failed"}
        try:
            if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
                raise ValueError("manifest is outside the archive")
            record = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=backref.unique_keys)
            name = record["artifact_name"]
            if (not isinstance(name, str) or name in ("", ".", "..")
                    or "/" in name or "\\" in name):
                raise ValueError("unsafe artifact filename")
            artifact = path.parent / name
            if artifact.is_symlink() or not artifact.resolve().is_relative_to(root.resolve()):
                raise ValueError("artifact is outside the archive")
            verified = backref.verify(artifact, path)
            reset = verified["reset_date"]
            bounds = verified["ledger_range"]
            by_reset.setdefault(reset, []).append((bounds["first"], bounds["last"]))
            row.update(status="byte-match", reset_date=reset, ledger_range=bounds,
                       artifact_sha256=verified["artifact_sha256"])
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            row["error"] = str(exc)
        results.append(row)
    return {"scope": "Byte matches only; declared coverage is not independently pinned or decoded.",
            "results": results, "resets": {date: coverage(ranges) for date, ranges in sorted(by_reset.items())},
            "failed": sum(row["status"] == "failed" for row in results)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("resets", "list"):
        cmd = sub.add_parser(name)
        if name == "list":
            cmd.add_argument("reset")
        cmd.add_argument("--limit", type=int, default=100)
        cmd.add_argument("--token", help="Continuation token from previous page")
    fetch = sub.add_parser("fetch")
    fetch.add_argument("reset")
    fetch.add_argument("key")
    fetch.add_argument("--archive", type=Path, required=True)
    fetch.add_argument("--max-bytes", type=int, default=1024**3)
    check = sub.add_parser("audit")
    check.add_argument("archive", type=Path)
    args = parser.parse_args()
    try:
        if args.command in ("resets", "list"):
            report = list_page(getattr(args, "reset", None), args.token, args.limit)
        elif args.command == "fetch":
            report = collect(args.reset, args.key, args.archive, args.max_bytes)
        else:
            report = audit(args.archive)
        print(json.dumps(report, indent=2))
        return 1 if report.get("failed") else 0
    except (OSError, ValueError, TypeError, ET.ParseError) as exc:
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
