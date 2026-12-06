"""S3-compatible object storage using conditional, single-request publication."""

from contextlib import contextmanager
import hashlib
import io
import tempfile
from urllib.parse import urlsplit

from botocore.exceptions import ClientError

if __package__:
    from .object_storage import COPY_BUFFER, ObjectInfo, validate_key, validate_prefix
else:
    from object_storage import COPY_BUFFER, ObjectInfo, validate_key, validate_prefix

# A conservative portable single-PUT ceiling; larger objects need a separate
# conditional multipart implementation. Never silently use an overwrite upload.
MAX_PUT_BYTES = 5_000_000_000
SPOOL_BYTES = 8 * 1024 * 1024
SERVER_SIDE_ENCRYPTION = "AES256"


def _require_https(endpoint, *, request=False):
    parsed = urlsplit(endpoint)
    if (parsed.scheme != "https" or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or parsed.fragment or (parsed.query and not request)):
        raise ValueError("S3 endpoint must use HTTPS without embedded credentials")


def _require_encrypted_transport(request, **kwargs):
    # Validate the final SDK URL, including endpoint resolution and retries.
    _require_https(request.url, request=True)


class _ReadStream(io.RawIOBase):
    """Keep botocore's length validation active inside a with statement."""

    def __init__(self, body):
        super().__init__()
        self.body = body

    def readable(self):
        return True

    def read(self, size=-1):
        if self.closed:
            raise ValueError("I/O operation on closed object")
        if size == 0:
            return b""
        return self.body.read(None if size is None or size < 0 else size)

    def readinto(self, buffer):
        data = self.read(len(buffer))
        buffer[:len(data)] = data
        return len(data)

    def close(self):
        if not self.closed:
            try:
                self.body.close()
            finally:
                super().close()


class S3ObjectStorage:
    """ObjectStorage implementation for a trusted, dedicated bucket namespace.

    Accept a configured S3 client, keeping SDK configuration and credentials
    outside the portable interface. Injected clients must verify certificates.
    The endpoint must honor If-None-Match and AES256 encryption.
    """

    def __init__(self, client, bucket, *, prefix="", max_put_bytes=MAX_PUT_BYTES):
        if (not isinstance(bucket, str) or not bucket or "/" in bucket
                or any(char.isspace() or ord(char) < 32 for char in bucket)):
            raise ValueError("Invalid storage bucket")
        if type(max_put_bytes) is not int or not 0 <= max_put_bytes <= MAX_PUT_BYTES:
            raise ValueError("Invalid single-PUT size limit")
        _require_https(client.meta.endpoint_url)
        # Botocore's pinned HTTP transport exposes the effective verification
        # setting here, including for explicitly injected clients.
        if not client._endpoint.http_session._verify:
            raise ValueError("S3 TLS certificate verification is required")
        client.meta.events.register("before-send.s3", _require_encrypted_transport,
                                    unique_id="archive-require-https")
        self.client = client
        self.bucket = bucket
        self.prefix = validate_prefix(prefix)
        if self.prefix and not self.prefix.endswith("/"):
            self.prefix += "/"
        self.max_put_bytes = max_put_bytes

    @classmethod
    def connect(cls, bucket, *, endpoint_url=None, region_name="us-east-1",
                prefix="", addressing_style="path", max_put_bytes=MAX_PUT_BYTES):
        """Use the SDK credential chain and standard TLS verification."""
        import boto3
        from botocore.config import Config

        if endpoint_url is not None:
            _require_https(endpoint_url)
        if addressing_style not in ("auto", "path", "virtual"):
            raise ValueError("Invalid S3 addressing style")
        client = boto3.client(
            "s3", endpoint_url=endpoint_url, region_name=region_name, verify=True,
            config=Config(s3={"addressing_style": addressing_style},
                          ignore_configured_endpoint_urls=True,
                          request_checksum_calculation="when_required",
                          response_checksum_validation="when_required"),
        )
        return cls(client, bucket, prefix=prefix, max_put_bytes=max_put_bytes)

    def _remote_key(self, key):
        return self.prefix + validate_key(key)

    @staticmethod
    def _info(key, size, version_id=None):
        if type(size) is not int or size < 0:
            raise ValueError("Invalid S3 object size")
        if version_id is not None and (not isinstance(version_id, str) or not version_id):
            raise ValueError("Invalid S3 object version identifier")
        return ObjectInfo(key, size, version_id)

    @contextmanager
    def _read_errors(self, key):
        try:
            yield
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code")
            if code in ("NoSuchKey", "NotFound", "404"):
                raise FileNotFoundError(key) from exc
            raise

    def head(self, key):
        remote_key = self._remote_key(key)
        with self._read_errors(key):
            result = self.client.head_object(Bucket=self.bucket, Key=remote_key)
        return self._info(key, result["ContentLength"], result.get("VersionId"))

    def open(self, key):
        remote_key = self._remote_key(key)
        with self._read_errors(key):
            result = self.client.get_object(Bucket=self.bucket, Key=remote_key)
        return _ReadStream(result["Body"])

    def put(self, key, source):
        remote_key = self._remote_key(key)
        # Stage the entire input before making a request. This supports
        # nonseekable streams and prevents partial publication on read errors.
        # Only a bounded amount is kept in memory; the rest uses local disk.
        with tempfile.SpooledTemporaryFile(max_size=SPOOL_BYTES, mode="w+b") as stage:
            size = 0
            digest = hashlib.sha256()
            while True:
                chunk = source.read(COPY_BUFFER)
                if not isinstance(chunk, bytes):
                    raise TypeError("Object source must return bytes")
                if not chunk:
                    break
                size += len(chunk)
                if size > self.max_put_bytes:
                    raise ValueError("Object exceeds single-PUT size limit")
                stage.write(chunk)
                digest.update(chunk)
            stage.seek(0)
            try:
                result = self.client.put_object(
                    Bucket=self.bucket, Key=remote_key, Body=stage,
                    ContentLength=size, IfNoneMatch="*",
                    ServerSideEncryption=SERVER_SIDE_ENCRYPTION,
                )
                if result.get("ServerSideEncryption") != SERVER_SIDE_ENCRYPTION:
                    raise ValueError("S3 did not confirm requested server-side encryption")
            except ClientError as exc:
                code = exc.response.get("Error", {}).get("Code")
                if code in ("PreconditionFailed", "412"):
                    raise FileExistsError(key) from exc
                # A 409 conflict, unsupported condition, or ambiguous failure
                # must not fall back to an unconditional upload.
                raise
        # Independently verify the bytes returned by a fresh GET. ETags may
        # be opaque, encrypted, or multipart identifiers, not content hashes.
        # Failure after PUT is ambiguous: never delete or overwrite the key.
        self._verify_upload(key, size, digest.digest())
        return self._info(key, size, result.get("VersionId"))

    def _verify_upload(self, key, expected_size, expected_digest):
        digest = hashlib.sha256()
        size = 0
        with self.open(key) as stream:
            while True:
                chunk = stream.read(COPY_BUFFER)
                if not chunk:
                    break
                size += len(chunk)
                if size > expected_size:
                    raise ValueError("S3 upload verification size mismatch")
                digest.update(chunk)
        if size != expected_size:
            raise ValueError("S3 upload verification size mismatch")
        if digest.digest() != expected_digest:
            raise ValueError("S3 upload verification SHA-256 mismatch")

    def list(self, prefix=""):
        requested = self.prefix + validate_prefix(prefix)
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=requested):
            for row in page.get("Contents", []):
                remote_key = row["Key"]
                if not isinstance(remote_key, str) or not remote_key.startswith(requested):
                    raise ValueError("S3 listing returned an object outside the requested prefix")
                key = validate_key(remote_key[len(self.prefix):])
                yield self._info(key, row["Size"])
