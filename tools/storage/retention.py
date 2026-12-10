"""Configure and verify AWS S3 versioning for a dedicated archive bucket."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import json
import re


def ensure_versioning(client, bucket, owner, *, apply=False):
    """Check versioning; enable it only when explicitly requested."""
    if not isinstance(bucket, str) or not re.fullmatch(
            r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket):
        raise ValueError("Use a dedicated DNS-safe bucket name without dots")
    if not isinstance(owner, str) or not re.fullmatch(r"[0-9]{12}", owner):
        raise ValueError("Expected bucket owner must be a 12-digit AWS account ID")
    if type(apply) is not bool:
        raise ValueError("Apply must be a boolean")
    target = {"Bucket": bucket, "ExpectedBucketOwner": owner}
    before = client.get_bucket_versioning(**target).get("Status")
    if before not in (None, "Suspended", "Enabled"):
        raise ValueError("Unexpected bucket versioning status")
    changed = False
    after = before
    if apply and before != "Enabled":
        client.put_bucket_versioning(
            **target, VersioningConfiguration={"Status": "Enabled"})
        changed = True
        after = client.get_bucket_versioning(**target).get("Status")
    if after != "Enabled":
        raise ValueError("Bucket versioning is not confirmed enabled")
    return {"bucket": bucket, "versioning": after, "changed": changed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--expected-owner", required=True)
    parser.add_argument("--region", required=True)
    parser.add_argument("--apply", action="store_true",
                        help="Enable versioning if it is not already enabled")
    args = parser.parse_args()

    import boto3
    from botocore.config import Config
    from botocore.exceptions import BotoCoreError, ClientError

    try:
        # Administrative calls deliberately target AWS, not arbitrary
        # S3-compatible endpoints or implicit SDK endpoint overrides.
        client = boto3.client("s3", region_name=args.region, verify=True,
                              config=Config(ignore_configured_endpoint_urls=True))
        try:
            report = ensure_versioning(client, args.bucket, args.expected_owner,
                                       apply=args.apply)
        finally:
            client.close()
    except (ValueError, BotoCoreError, ClientError) as exc:
        parser.exit(1, f"Versioning configuration failed: {exc}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
