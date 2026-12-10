#!/usr/bin/env python3
"""Export reset-qualified close-time metadata from byte- and sequence-checked batches."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import json
from pathlib import Path

from import_time_range import catalog_rows
from testnet_archive import audit, DEFAULT_DECODED_LIMIT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--max-decoded-bytes", type=int, default=DEFAULT_DECODED_LIMIT)
    args = parser.parse_args()
    try:
        report = catalog_rows(audit(args.archive, include_timestamps=True,
                                    max_decoded_bytes=args.max_decoded_bytes))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"error: {exc}\n")
    print(json.dumps(report, separators=(",", ":")))


if __name__ == "__main__":
    main()
