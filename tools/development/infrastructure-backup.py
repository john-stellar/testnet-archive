#!/usr/bin/env python3
"""Back up reviewed, tracked infrastructure templates from one Git revision."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile


# Deliberately exact paths: never scan a checkout, home directory, or provider.
CONFIG_PATHS = (
    ".github/workflows/deploy-database-migrations.yml",
    ".github/workflows/infrastructure-backup.yml",
    ".node-version",
    ".python-version",
    "deploy/README.md",
    "deploy/development/README.md",
    "deploy/environment.md",
    "deploy/infrastructure-backup.md",
    "deploy/postgres/README.md",
    "deploy/postgres/compose.yml",
    "deploy/postgres/roles.sql",
    "deploy/public-origin/README.md",
    "deploy/public-origin/nginx.conf",
    "deploy/systemd/README.md",
    "deploy/systemd/deploy-worker.py",
    "deploy/systemd/testnet-archive-audit.timer",
    "deploy/systemd/testnet-archive-collect.timer",
    "deploy/systemd/testnet-archive-db-backup.service",
    "deploy/systemd/testnet-archive-db-backup.timer",
    "deploy/systemd/testnet-archive-import-alerts.service",
    "deploy/systemd/testnet-archive-import-alerts.timer",
    "deploy/systemd/testnet-archive-inventory.service",
    "deploy/systemd/testnet-archive-inventory.timer",
    "deploy/systemd/testnet-archive-object-audit.service",
    "deploy/systemd/testnet-archive-object-audit.timer",
    "deploy/systemd/testnet-archive-worker.service",
    "deploy/systemd/testnet-archive@.service",
    "deploy/worker/Dockerfile",
    "deploy/worker/Dockerfile.dockerignore",
    "deploy/worker/README.md",
    "deploy/worker/requirements-worker.txt",
    "requirements.txt",
    "tools/development/infrastructure-backup.py",
    "vercel.json",
)
MANIFEST = "configuration-manifest.json"


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args])


def digest(data):
    return hashlib.sha256(data).hexdigest()


def snapshot(repo, revision, output):
    """Publish a new ZIP only after all listed regular Git blobs are captured."""
    output = Path(output)
    commit = git(repo, "rev-parse", "--verify", "--end-of-options",
                 revision + "^{commit}").decode().strip()
    entries = {}
    for record in git(repo, "ls-tree", "-z", commit, "--", *CONFIG_PATHS).split(b"\0"):
        if not record:
            continue
        metadata, path = record.split(b"\t", 1)
        mode, kind, oid = metadata.decode().split()
        name = path.decode()
        if kind != "blob" or mode not in ("100644", "100755"):
            raise ValueError(f"Configuration is not a regular tracked file: {name}")
        entries[name] = (mode, oid)
    if set(entries) != set(CONFIG_PATHS):
        raise ValueError("Configuration allowlist does not match revision")

    manifest = {"version": 1, "commit": commit, "files": {}}
    # A private temporary file on the same filesystem permits atomic,
    # non-replacing publication; a failed snapshot leaves no final file.
    with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as staged:
        temporary = Path(staged.name)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name in sorted(entries):
                mode, oid = entries[name]
                data = git(repo, "cat-file", "blob", oid)
                archive.writestr(name, data)
                manifest["files"][name] = {"sha256": digest(data), "mode": mode}
            archive.writestr(MANIFEST, json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        verify(temporary)
        os.link(temporary, output)
    finally:
        temporary.unlink()
    return manifest


def verify(path):
    """Check member inventory and content digests without extracting files."""
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or set(names) != set(CONFIG_PATHS) | {MANIFEST}:
            raise ValueError("Unexpected configuration backup member inventory")
        manifest = json.loads(archive.read(MANIFEST))
        if manifest["version"] != 1 or set(manifest["files"]) != set(CONFIG_PATHS):
            raise ValueError("Unexpected configuration manifest")
        for name, metadata in manifest["files"].items():
            if metadata["mode"] not in ("100644", "100755"):
                raise ValueError(f"Invalid configuration mode: {name}")
            if digest(archive.read(name)) != metadata["sha256"]:
                raise ValueError(f"Configuration digest mismatch: {name}")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    create = sub.add_parser("create")
    create.add_argument("--repo", type=Path, default=Path("."))
    create.add_argument("--revision", default="HEAD")
    create.add_argument("output", type=Path)
    check = sub.add_parser("verify")
    check.add_argument("backup", type=Path)
    args = parser.parse_args()
    if args.action == "create":
        manifest = snapshot(args.repo, args.revision, args.output)
    else:
        manifest = verify(args.backup)
    print(f"Verified configuration backup for {manifest['commit']}")


if __name__ == "__main__":
    main()
