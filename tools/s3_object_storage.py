"""S3-compatible object storage using conditional publication."""

from contextlib import contextmanager
import hashlib
import io
import logging
import tempfile
import time
from urllib.parse import urlsplit

from botocore.exceptions import (
    ClientError, IncompleteReadError, ReadTimeoutError, ResponseStreamingError,
)

if __package__:
    from .object_storage import COPY_BUFFER, ObjectInfo, validate_key, validate_prefix
else:
    from object_storage import COPY_BUFFER, ObjectInfo, validate_key, validate_prefix

# Portable single-PUT ceiling and bounded, sequential multipart limits.
MAX_PUT_BYTES = 5_000_000_000
MIN_PART_BYTES = 5 * 1024 * 1024
DEFAULT_PART_BYTES = 64 * 1024 * 1024
MAX_PARTS = 10_000
SPOOL_BYTES = 8 * 1024 * 1024
SERVER_SIDE_ENCRYPTION = "AES256"
RETRY_ATTEMPTS = 3


def _retry_readback(operation):
    """Retry a complete verification read, never a partially consumed stream."""
    for attempt in range(RETRY_ATTEMPTS):
        try:
            return operation()
        except (IncompleteReadError, ReadTimeoutError, ResponseStreamingError):
            if attempt + 1 == RETRY_ATTEMPTS:
                raise
            time.sleep(2 ** attempt)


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

    def __init__(self, client, bucket, *, prefix="", max_put_bytes=DEFAULT_PART_BYTES,
                 part_bytes=DEFAULT_PART_BYTES, max_object_bytes=None):
        if (not isinstance(bucket, str) or not bucket or "/" in bucket
                or any(char.isspace() or ord(char) < 32 for char in bucket)):
            raise ValueError("Invalid storage bucket")
        if type(max_put_bytes) is not int or not 0 <= max_put_bytes <= MAX_PUT_BYTES:
            raise ValueError("Invalid single-PUT size limit")
        if type(part_bytes) is not int or not MIN_PART_BYTES <= part_bytes <= DEFAULT_PART_BYTES:
            raise ValueError("Invalid multipart part size")
        multipart_limit = part_bytes * MAX_PARTS
        if max_object_bytes is None:
            max_object_bytes = multipart_limit
        if type(max_object_bytes) is not int or not 0 <= max_object_bytes <= multipart_limit:
            raise ValueError("Invalid object size limit")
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
        self.part_bytes = part_bytes
        self.max_object_bytes = max_object_bytes

    @classmethod
    def connect(cls, bucket, *, endpoint_url=None, region_name="us-east-1",
                prefix="", addressing_style="path", max_put_bytes=DEFAULT_PART_BYTES,
                part_bytes=DEFAULT_PART_BYTES, max_object_bytes=None):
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
                          retries={"mode": "standard", "total_max_attempts": RETRY_ATTEMPTS},
                          ignore_configured_endpoint_urls=True,
                          request_checksum_calculation="when_required",
                          response_checksum_validation="when_required"),
        )
        return cls(client, bucket, prefix=prefix, max_put_bytes=max_put_bytes,
                   part_bytes=part_bytes, max_object_bytes=max_object_bytes)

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
        return self._put(key, source, reuse=False)

    def put_or_verify(self, key, source):
        """Publish once or verify an identical immutable object on replay."""
        return self._put(key, source, reuse=True)

    def _put(self, key, source, *, reuse):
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
                if len(chunk) > COPY_BUFFER:
                    raise ValueError("Object source exceeded requested read size")
                if size > self.max_object_bytes:
                    raise ValueError("Object exceeds configured size limit")
                stage.write(chunk)
                digest.update(chunk)
            stage.seek(0)
            try:
                if size <= self.max_put_bytes:
                    result = self._conditional_write(
                        key, self.client.put_object, Bucket=self.bucket, Key=remote_key,
                        Body=stage, ContentLength=size, IfNoneMatch="*",
                        ServerSideEncryption=SERVER_SIDE_ENCRYPTION,
                    )
                else:
                    result = self._put_multipart(key, remote_key, stage, size)
            except FileExistsError:
                if not reuse:
                    raise
                return _retry_readback(lambda: self._verify_existing(
                    key, remote_key, size, digest.digest(),
                ))
            self._require_encryption(result)
        # Verify both publication paths with a fresh GET. ETags are not
        # content hashes. Never delete or overwrite on a readback failure.
        _retry_readback(lambda: self._verify_upload(key, size, digest.digest()))
        return self._info(key, size, result.get("VersionId"))

    @staticmethod
    def _require_encryption(result):
        if result.get("ServerSideEncryption") != SERVER_SIDE_ENCRYPTION:
            raise ValueError("S3 did not confirm requested server-side encryption")

    @staticmethod
    def _conditional_write(key, operation, **kwargs):
        try:
            return operation(**kwargs)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code")
            if code in ("PreconditionFailed", "412"):
                raise FileExistsError(key) from exc
            # Never retry an ambiguous conflict as an unconditional upload.
            raise

    def _put_multipart(self, key, remote_key, stage, size):
        params = {"Bucket": self.bucket, "Key": remote_key}
        created = self.client.create_multipart_upload(
            **params, ServerSideEncryption=SERVER_SIDE_ENCRYPTION,
        )
        upload = {**params, "UploadId": created["UploadId"]}
        try:
            self._require_encryption(created)
            parts = []
            remaining = size
            while remaining:
                length = min(remaining, self.part_bytes)
                data = stage.read(length)
                if len(data) != length:
                    raise OSError("Staged object ended before expected size")
                number = len(parts) + 1
                result = self.client.upload_part(
                    **upload, PartNumber=number, Body=data, ContentLength=length,
                )
                # ETags are completion tokens, not independent integrity proofs.
                parts.append({"PartNumber": number, "ETag": result["ETag"]})
                del data
                remaining -= length
            return self._conditional_write(
                key, self.client.complete_multipart_upload, **upload,
                MultipartUpload={"Parts": parts}, IfNoneMatch="*",
            )
        except BaseException:
            # Abort only this upload ID, never an existing or completed object.
            # Preserve the original error if the cleanup request also fails.
            try:
                self.client.abort_multipart_upload(**upload)
            except Exception:
                logging.getLogger(__name__).warning(
                    "Unable to abort S3 multipart upload; check lifecycle cleanup"
                )
            raise

    def _verify_existing(self, key, remote_key, size, digest):
        # Read bytes and version metadata from the same response. Never trust
        # a size-only match, ETag, or unconditional PUT.
        with self._read_errors(key):
            existing = self.client.get_object(Bucket=self.bucket, Key=remote_key)
        with _ReadStream(existing["Body"]) as stream:
            self._require_encryption(existing)
            info = self._info(key, existing["ContentLength"], existing.get("VersionId"))
            if info.size_bytes != size:
                raise ValueError("S3 upload verification size mismatch")
            self._verify_stream(stream, size, digest)
        return info

    def _verify_upload(self, key, expected_size, expected_digest):
        with self.open(key) as stream:
            self._verify_stream(stream, expected_size, expected_digest)

    @staticmethod
    def _verify_stream(stream, expected_size, expected_digest):
        digest = hashlib.sha256()
        size = 0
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
