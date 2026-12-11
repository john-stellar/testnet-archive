"""Explicitly select an isolated deployment destination for archive storage."""

import os
import re
from urllib.parse import urlsplit

if __package__:
    from .s3_object_storage import S3ObjectStorage, _require_https
else:
    from s3_object_storage import S3ObjectStorage, _require_https


def storage_settings(environ=None):
    """Validate the selected storage deployment without creating an SDK client."""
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
    endpoint = env.get(stem + "ENDPOINT") or None
    if endpoint is not None:
        try:
            if any(char.isspace() or ord(char) < 32 for char in endpoint):
                raise ValueError
            _require_https(endpoint)
            urlsplit(endpoint).port
        except (TypeError, ValueError):
            raise ValueError("Invalid selected storage endpoint") from None
    style = env.get(stem + "ADDRESSING_STYLE", "path")
    if style not in ("auto", "path", "virtual"):
        raise ValueError("Invalid selected storage addressing style")
    return bucket, {
        "endpoint_url": endpoint, "region_name": region,
        "prefix": deployment, "addressing_style": style,
    }


def connect_storage(environ=None):
    """Connect only to the explicitly selected deployment's storage bucket."""
    bucket, settings = storage_settings(environ)
    return S3ObjectStorage.connect(bucket, **settings)
