#!/usr/bin/env python3
"""Resume bulk downloads of reset-specific Galexie exports at batch boundaries."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[1]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import http.client
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from collection_ingestion import collect_bulk
import testnet_archive as archive
from import_progress import Progress


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--reset", help="Collect one reset date")
    scope.add_argument("--all", action="store_true", help="Collect every listed reset, including the newest")
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=1000, help="S3 listing page size")
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--progress-file", type=Path, help="Private absolute path for live bulk progress snapshots")
    parser.add_argument("--max-bytes", type=int, default=1024**3)
    parser.add_argument("--max-decoded-bytes", type=int, default=archive.DEFAULT_DECODED_LIMIT)
    args = parser.parse_args(argv)
    progress = None
    try:
        progress = Progress(args.progress_file) if args.progress_file else None
        report = collect_bulk(args.archive, args.reset, max_bytes=args.max_bytes,
                              max_decoded_bytes=args.max_decoded_bytes,
                              limit=args.limit, attempts=args.attempts, progress=progress)
    except (OSError, ValueError, TypeError, ET.ParseError, http.client.HTTPException) as exc:
        if progress is not None:
            progress.interrupt()
        parser.exit(1, f"error: {exc}\n")
    except KeyboardInterrupt:
        if progress is not None:
            progress.interrupt()
        raise
    print(json.dumps(report, indent=2))
    return int(bool(report["failed"]))


if __name__ == "__main__":
    sys.exit(main())
