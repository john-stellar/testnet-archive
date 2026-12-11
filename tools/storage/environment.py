"""Explicitly select an isolated deployment destination for archive storage."""

import os
import re

if __package__:
    from .s3_object_storage import S3ObjectStorage
else:
    from s3_object_storage import S3ObjectStorage


def connect_storage(environ=None):
    """Connect only to the explicitly selected deployment's storage bucket."""
    env = os.environ if environ is None else environ
    deployment = env.get("TESTNET_ARCHIVE_STORAGE_ENVIRONMENT")
    if deployment not in ("production", "staging", "development"):
        raise ValueError("Select production, staging, or development storage explicitly")
    stem = "TESTNET_ARCHIVE_" + deployment.upper() + "_STORAGE_"
    bucket = env.get(stem + "BUCKET", "")
    if (not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket)
            or not bucket.endswith("-" + deployment)):
        raise ValueError("Storage bucket must end in -" + deployment)
    region = env.get(stem + "REGION", "us-east-1")
    if not region or any(char.isspace() for char in region):
        raise ValueError("Invalid storage region")
    return S3ObjectStorage.connect(
        bucket, endpoint_url=env.get(stem + "ENDPOINT") or None,
        region_name=region, prefix=deployment,
        addressing_style=env.get(stem + "ADDRESSING_STYLE", "path"),
    )
