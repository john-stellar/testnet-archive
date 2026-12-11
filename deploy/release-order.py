#!/usr/bin/env python3
"""Run an operator's release adapter in dependency order, stopping on failure."""

import argparse
import fcntl
from pathlib import Path
import re
import subprocess
import sys


STAGES = (
    "preflight",
    "drain-writers",
    "backup",
    "migrate",
    "deploy-api",
    "verify-api",
    "deploy-worker",
    "verify-worker",
    "promote-frontend",
    "verify-frontend",
)


def release(adapter, environment, revision, lock_path):
    """Hold an environment-specific local lock through the final smoke check."""
    if environment not in ("staging", "production"):
        raise ValueError("An explicit deployment environment is required")
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("A full release commit SHA is required")
    adapter = Path(adapter)
    lock_path = Path(lock_path)
    if not adapter.is_absolute() or not lock_path.is_absolute():
        raise ValueError("Adapter and lock paths must be absolute")
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for stage in STAGES:
            print(f"{environment}: {stage}", flush=True)
            result = subprocess.run([str(adapter), environment, revision, stage],
                                    stdin=subprocess.DEVNULL, check=False)
            if result.returncode != 0:
                print(f"Release stopped at {stage}; reconcile before retrying.",
                      file=sys.stderr)
                return 1
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adapter", required=True, type=Path)
    parser.add_argument("--environment", required=True, choices=("staging", "production"))
    parser.add_argument("--revision", required=True)
    parser.add_argument("--lock", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        return release(args.adapter, args.environment, args.revision, args.lock)
    except (OSError, ValueError):
        print("Release unavailable or already running; no further stages executed.",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
