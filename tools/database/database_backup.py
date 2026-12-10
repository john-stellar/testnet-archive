"""Create an immutable, checked PostgreSQL logical backup on private storage."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
from uuid import uuid4


def run_command(arguments):
    # Do not include connection strings or server diagnostics in service logs.
    subprocess.run(arguments, check=True, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def backup(root):
    """Publish a complete backup directory, without replacing older copies."""
    if bool(os.environ.get("PGDATABASE")) == bool(os.environ.get("PGSERVICE")):
        raise ValueError("Select exactly one database via PGDATABASE or PGSERVICE")
    root = Path(root)
    if root.is_symlink():
        raise ValueError("Backup destination must not be a symlink")
    info = root.stat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) & 0o077):
        raise ValueError("Backup destination must be a private operator-owned directory")

    fd = os.open(root / ".backup.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        started = datetime.now(timezone.utc)
        name = started.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex
        destination = root / name
        stage = Path(tempfile.mkdtemp(prefix=".incomplete-", dir=root))
        try:
            dump = stage / "archive.dump"
            # pg_dump uses one consistent database snapshot; libpq supplies
            # connection identity and authentication outside the command line.
            run_command(["pg_dump", "--format=custom", "--no-password",
                         "--file", str(dump)])
            with dump.open("rb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                digest = hashlib.sha256()
                size = 0
                while chunk := stream.read(1024 * 1024):
                    size += len(chunk)
                    digest.update(chunk)
                if not size:
                    raise ValueError("Empty database dump")
                os.fsync(stream.fileno())
            # Read the whole archive into discarded SQL, not just its TOC.
            # This is a format/readability check, not a database restore.
            run_command(["pg_restore", "--exit-on-error", "--file",
                         os.devnull, str(dump)])
            report = {
                "format": "postgresql-custom",
                "started_at": started.isoformat(),
                "completed_at": datetime.now(timezone.utc).isoformat(),
                "filename": "archive.dump",
                "size_bytes": size,
                "sha256": digest.hexdigest(),
            }
            manifest = stage / "manifest.json"
            with os.fdopen(os.open(manifest, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                                   0o600), "w", encoding="utf-8") as stream:
                json.dump(report, stream, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            sync_directory(stage)
            if os.path.lexists(destination):
                raise FileExistsError("Backup destination already exists")
            # Staging and publication are on the same private filesystem.
            stage.rename(destination)
            sync_directory(root)
            return {"snapshot": name, **report}
        finally:
            if stage.exists():
                shutil.rmtree(stage)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        report = backup(args.output)
    except (OSError, ValueError, subprocess.SubprocessError):
        parser.exit(1, "Database backup failed; check configuration, access, capacity, "
                       "lock contention, and PostgreSQL client compatibility.\n")
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
