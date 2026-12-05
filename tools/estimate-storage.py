#!/usr/bin/env python3
"""Estimate compressed Testnet archive storage from public object listings."""

import argparse
import http.client
import json
import sys
import xml.etree.ElementTree as ET


from datalake_discovery import iter_entries, estimate, list_page


def entries(page_reader, reset=None, *, attempts=3):
    """Compatibility adapter for the former CLI pagination helper."""
    return iter_entries(reset, page_loader=page_reader, attempts=attempts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--attempts", type=int, choices=range(1, 9), default=3)
    args = parser.parse_args()
    try:
        report = estimate(list_page, attempts=args.attempts)
    except (OSError, ValueError, TypeError, ET.ParseError, http.client.HTTPException) as exc:
        parser.exit(1, f"error: {exc}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    sys.exit(main())
