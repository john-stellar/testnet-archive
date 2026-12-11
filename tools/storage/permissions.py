"""Generate least-privilege AWS S3 policies for isolated archive roles.

This module only produces policy documents; it never connects to a provider.
"""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import json
import re


def _bucket(name):
    if (not isinstance(name, str)
            or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", name)
            or ".." in name
            or re.fullmatch(r"[0-9]+(?:\.[0-9]+){3}", name)):
        raise ValueError("Expected a literal S3 bucket name")
    return "arn:aws:s3:::" + name


def _prefix(value):
    if (not isinstance(value, str)
            or not re.fullmatch(r"[A-Za-z0-9._/-]+", value)
            or any(part in ("", ".", "..") for part in value.split("/"))):
        raise ValueError("Expected a nonempty literal archive prefix without a trailing slash")
    return value + "/"


def _allow(actions, resource, **extra):
    return {"Effect": "Allow", "Action": actions, "Resource": resource, **extra}


def _policy(*statements):
    return {"Version": "2012-10-17", "Statement": list(statements)}


def archive_deletion_denials(bucket_arn, object_arn):
    """Protect a validated archive namespace and its bucket from runtime deletion."""
    return [
        {"Effect": "Deny", "Action": [
            "s3:DeleteObject", "s3:DeleteObjectVersion",
            "s3:BypassGovernanceRetention", "s3:PutObjectRetention",
            "s3:PutObjectLegalHold",
        ], "Resource": object_arn},
        {"Effect": "Deny", "Action": [
            "s3:DeleteBucket", "s3:PutLifecycleConfiguration",
            "s3:PutBucketVersioning", "s3:PutBucketObjectLockConfiguration",
        ], "Resource": bucket_arn},
    ]


def storage_policies(ingestion_bucket, publication_bucket, *, prefix="testnet"):
    """Return separate identity policies; no anonymous access is enabled."""
    private = _bucket(ingestion_bucket)
    public = _bucket(publication_bucket)
    if private == public:
        raise ValueError("Ingestion and publication must use distinct buckets")
    namespace = _prefix(prefix)
    private_objects = private + "/" + namespace + "*"
    public_objects = public + "/" + namespace + "*"
    denials = [
        *archive_deletion_denials(private, private_objects),
        *archive_deletion_denials(public, public_objects),
    ]
    policies = {
        "ingestion": _policy(
            _allow(["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"], private_objects),
            _allow(["s3:ListBucket"], private, Condition={
                "StringLike": {"s3:prefix": [namespace, namespace + "*"]}
            }),
        ),
        "publisher": _policy(
            _allow(["s3:GetObject"], private_objects),
            _allow(["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"], public_objects),
        ),
        "download": _policy(_allow(["s3:GetObject"], public_objects)),
    }
    for policy in policies.values():
        policy["Statement"].extend(denials)
    return policies


def anonymous_download_policy(ingestion_bucket, publication_bucket, *, prefix="testnet"):
    """Opt-in bucket policy for direct anonymous GET/HEAD of published objects."""
    download = storage_policies(ingestion_bucket, publication_bucket, prefix=prefix)
    statement = download["download"]["Statement"][0]
    return _policy({**statement, "Principal": "*"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ingestion_bucket")
    parser.add_argument("publication_bucket")
    parser.add_argument("--prefix", default="testnet")
    parser.add_argument("--anonymous-download", action="store_true",
                        help="also emit an opt-in public bucket policy")
    args = parser.parse_args()
    policies = storage_policies(args.ingestion_bucket, args.publication_bucket,
                                prefix=args.prefix)
    if args.anonymous_download:
        policies["public_bucket"] = anonymous_download_policy(
            args.ingestion_bucket, args.publication_bucket, prefix=args.prefix)
    print(json.dumps(policies, indent=2))


if __name__ == "__main__":
    main()
