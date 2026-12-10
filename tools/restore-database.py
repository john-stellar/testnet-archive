#!/usr/bin/env python3
"""Restore a trusted, pinned PostgreSQL custom dump into a new database."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[1]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import hashlib
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path


def database_name(value):
    # A bare database name, never a URI, conninfo string, or client option.
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", value):
        raise ValueError("Expected a simple lowercase PostgreSQL database name")
    return value


def stage_dump(source, destination, expected_sha256):
    if not re.fullmatch(r"[a-fA-F0-9]{64}", expected_sha256):
        raise ValueError("Expected an independently retained SHA-256 digest")
    digest = hashlib.sha256()
    with Path(source).open("rb") as reader, destination.open("xb") as writer:
        if not stat.S_ISREG(os.fstat(reader.fileno()).st_mode):
            raise ValueError("Backup must be a regular file")
        if reader.read(5) != b"PGDMP":
            raise ValueError("Expected a PostgreSQL custom-format dump")
        reader.seek(0)
        for chunk in iter(lambda: reader.read(1024 * 1024), b""):
            digest.update(chunk)
            writer.write(chunk)
    if digest.hexdigest() != expected_sha256.lower():
        raise ValueError("Backup SHA-256 mismatch")


def run_client(*args):
    # Do not expose connection strings, SQL, archive contents, or credentials
    # in error output. libpq configuration is supplied by the operator.
    subprocess.run(args, check=True, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def restore(source, expected_sha256, target, maintenance="postgres"):
    target = database_name(target)
    maintenance = database_name(maintenance)
    if target in {maintenance, "postgres", "template0", "template1"}:
        raise ValueError("Target must be a new recovery database")

    # Restore exactly the bytes that passed the independent digest check.
    # The private staging directory also prevents replacing the original
    # dump between verification and pg_restore.
    with tempfile.TemporaryDirectory(prefix="archive-db-restore-") as folder:
        staged = Path(folder) / "backup.dump"
        stage_dump(source, staged, expected_sha256)
        run_client("pg_restore", "--list", str(staged))
        # No IF NOT EXISTS, --clean, --create, DROP DATABASE, or retry against
        # an existing target. CREATE DATABASE rejects name collisions.
        run_client("createdb", "--no-password", "--template=template0",
                   "--maintenance-db=" + maintenance, target)
        try:
            run_client("pg_restore", "--no-password", "--single-transaction",
                       "--exit-on-error", "--dbname=" + target, str(staged))
        except (OSError, subprocess.CalledProcessError) as exc:
            # Leave the newly created database quarantined for inspection.
            # Never automatically delete a database after a failed restore.
            raise RuntimeError("Restore failed; quarantine the new recovery database") from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--target-database", required=True)
    parser.add_argument("--maintenance-database", default="postgres")
    args = parser.parse_args()
    try:
        restore(args.backup, args.expected_sha256, args.target_database,
                args.maintenance_database)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError):
        print("Database recovery failed; inspect the trusted backup, connection "
              "configuration, and recovery target. Never publish a failed target.",
              file=sys.stderr)
        return 1
    print("Database restored into a new target; validate before publication.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
