"""Read-only release-history gate for an operator-managed application rollback."""

import argparse
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
MIGRATION_PATHS = ("migrations/postgresql", "tools/database/migrations.py")


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                          text=True, check=False)


def preflight(root, current, target):
    for revision in (current, target):
        if not re.fullmatch(r"[0-9a-f]{40}", revision):
            raise ValueError("Use full lowercase commit SHAs from deployment records")
        result = git(root, "cat-file", "-t", revision)
        if result.returncode or result.stdout.strip() != "commit":
            raise ValueError("Both release commits must exist locally")
    if current == target:
        raise ValueError("Rollback target must differ from the current release")
    if git(root, "merge-base", "--is-ancestor", target, current).returncode:
        raise ValueError("Target must be an ancestor of the current release")
    result = git(root, "diff", "--quiet", "--no-ext-diff", current, target,
                 "--", *MIGRATION_PATHS)
    if result.returncode == 1:
        raise ValueError("Migration changes require explicit database compatibility review")
    if result.returncode:
        raise ValueError("Could not compare release migration files")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("current", help="Currently deployed full commit SHA")
    parser.add_argument("target", help="Previously verified full commit SHA")
    args = parser.parse_args()
    try:
        preflight(ROOT, args.current, args.target)
    except (ValueError, OSError) as error:
        parser.exit(1, f"Rollback preflight blocked: {error}\n")
    print("Release-history gate passed; live compatibility and operator approval still required.")


if __name__ == "__main__":
    main()
