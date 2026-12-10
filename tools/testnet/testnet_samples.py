#!/usr/bin/env python3
"""Download and verify bounded samples from two distinct historical resets."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import json
from pathlib import Path

import testnet_archive as archive
import testnet_backref as backref

MAX_BYTES = 64 * 1024**2
MAX_DECODED_BYTES = 256 * 1024**2


def pages(reset=None, *, limit=100, max_pages=100, listing=archive.list_page):
    token = None
    seen = set()
    for _ in range(max_pages):
        page = listing(reset, token, limit)
        yield page["entries"]
        token = page["next_token"]
        if not token:
            return
        if token in seen:
            raise ValueError("repeated listing continuation token")
        seen.add(token)
    raise ValueError("listing exceeds page budget")


def historical_resets(listing=archive.list_page):
    dates = sorted({entry["reset_date"] for page in pages(listing=listing)
                    for entry in page})
    if len(dates) < 3:
        raise ValueError("need at least two historical resets and a newer reset")
    # Exclude the newest listed reset; sample across the historical time span.
    return dates[0], dates[-2]


def select_sample(reset, listing=archive.list_page):
    # Prefer small objects from a bounded newest-first listing. This is not
    # a coverage survey or a random sample of all ledgers.
    for entries in pages(reset, max_pages=10, listing=listing):
        candidates = [entry for entry in entries if 0 < entry["size_bytes"] <= MAX_BYTES]
        if candidates:
            return min(candidates, key=lambda entry: (entry["size_bytes"], entry["key"]))
    raise ValueError(f"no eligible historical export for {reset}")


def sample(root, listing=archive.list_page, collector=archive.collect):
    results = []
    for reset in historical_resets(listing):
        entry = select_sample(reset, listing)
        result = collector(reset, entry["key"], root, MAX_BYTES,
                           max_decoded_bytes=MAX_DECODED_BYTES)
        manifest = backref.verify(result["artifact"], result["manifest"],
                                  result["artifact_sha256"], result["manifest_sha256"])
        if (manifest["reset_date"] != reset
                or manifest["ledger_range"] != {"first": entry["first"], "last": entry["last"]}
                or manifest["artifact_size_bytes"] != entry["size_bytes"]
                or manifest["source_uri"] != "s3://aws-public-blockchain/" + archive.PREFIX + reset + "/" + entry["key"]):
            raise ValueError(f"collected manifest differs from listing for {reset}")
        results.append({
            "reset_date": reset,
            "key": entry["key"],
            "ledger_range": manifest["ledger_range"],
            "source_uri": manifest["source_uri"],
            "captured_at_utc": manifest["captured_at_utc"],
            "size_bytes": manifest["artifact_size_bytes"],
            "decoded_size_bytes": result["decoded_size_bytes"],
            "artifact_sha256": result["artifact_sha256"],
            "manifest_sha256": result["manifest_sha256"],
            "source_headers": manifest["ingestion"]["source_headers"],
        })
    return {"scope": "Two historical samples; complete Zstandard frame, XDR batch header, and local byte integrity checked. Individual ledgers and consensus not verified.",
            "samples": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(sample(args.archive), indent=2))


if __name__ == "__main__":
    main()
