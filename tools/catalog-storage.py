#!/usr/bin/env python3
"""Publish immutable S3 objects with a PostgreSQL location index."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[1]))
import tools as _tools  # Configure grouped tool imports.

import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import sys

from database_pool import connect_utc
from storage_catalog import CatalogedS3Storage, StorageCatalog
from storage_environment import connect_storage
from tools.storage.production import (
    check_production, connect_production_catalog, ENVIRONMENT_SETTING,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    commands.add_parser("check-production", help="Check production catalog and bucket access")
    put = commands.add_parser("put")
    put.add_argument("key")
    put.add_argument("source", type=Path)
    lookup = commands.add_parser("lookup")
    lookup.add_argument("key")
    args = parser.parse_args()
    try:
        if args.command == "check-production":
            check_production(os.environ)
            print("Production database and storage connectivity verified")
            return 0
        if os.environ.get(ENVIRONMENT_SETTING) == "production":
            database = connect_production_catalog(os.environ)
        else:
            database = connect_utc(os.environ["TESTNET_ARCHIVE_STORAGE_CATALOG_DSN"])
        with database as connection:
            catalog = StorageCatalog(connection)
            if args.command == "init":
                catalog.initialize()
            elif args.command == "lookup":
                print(json.dumps([asdict(row) for row in catalog.locations(args.key)]))
            else:
                storage = CatalogedS3Storage(connect_storage(), catalog)
                with args.source.open("rb") as source:
                    info = storage.put_or_verify(args.key, source)
                print(json.dumps(asdict(storage.location(info))))
        return 0
    except Exception as exc:
        # Driver and SDK exceptions can include connection details.
        print("Storage catalog operation failed: " + type(exc).__name__, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
