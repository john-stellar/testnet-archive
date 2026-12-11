"""Generate narrowly scoped AWS S3 identity policies without credentials."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import json
import re

from tools.storage.permissions import archive_deletion_denials


def storage_policy(bucket, prefix, role):
    """Return a policy for one nonempty namespace in a general-purpose bucket."""
    if not isinstance(bucket, str) or not re.fullmatch(
            r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket):
        raise ValueError("Use a DNS-safe bucket name without dots")
    if not isinstance(prefix, str):
        raise ValueError("Invalid storage namespace")
    namespace = prefix.removesuffix("/")
    if not all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", part)
               for part in namespace.split("/")):
        raise ValueError("Use a nonempty literal storage namespace")
    if role not in ("reader", "publisher"):
        raise ValueError("Unknown storage role")

    bucket_arn = f"arn:aws:s3:::{bucket}"
    pattern = namespace + "/*"
    objects = f"{bucket_arn}/{pattern}"
    statements = [
        {
            "Effect": "Allow",
            "Action": "s3:ListBucket",
            "Resource": bucket_arn,
            "Condition": {"StringLike": {"s3:prefix": pattern}},
        },
        {
            "Effect": "Allow",
            "Action": "s3:GetObject",
            "Resource": objects,
        },
    ]
    statements.extend(archive_deletion_denials(bucket_arn, objects))
    if role == "publisher":
        statements.append({
            "Effect": "Allow",
            "Action": "s3:PutObject",
            "Resource": objects,
            "Condition": {"StringEquals": {"s3:if-none-match": "*"}},
        })
    return {"Version": "2012-10-17", "Statement": statements}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--prefix", required=True)
    parser.add_argument("--role", choices=("reader", "publisher"), required=True)
    args = parser.parse_args()
    try:
        policy = storage_policy(args.bucket, args.prefix, args.role)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(policy, indent=2))


if __name__ == "__main__":
    main()
