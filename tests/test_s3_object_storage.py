"""Offline SDK contract tests with explicit synthetic credentials."""

import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import boto3
from botocore.exceptions import ClientError, IncompleteReadError
from botocore.response import StreamingBody
from botocore.awsrequest import AWSRequest
from botocore.stub import ANY, Stubber

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from object_storage import LocalObjectStorage, ObjectInfo, copy_objects
from s3_object_storage import MIN_PART_BYTES, S3ObjectStorage, _require_encrypted_transport


class S3ObjectStorageTest(unittest.TestCase):
    def setUp(self):
        self.client = boto3.client("s3", region_name="us-east-1",
                                   endpoint_url="https://s3.example.test",
                                   aws_access_key_id="synthetic",
                                   aws_secret_access_key="synthetic")
        self.addCleanup(self.client.close)
        self.stub = Stubber(self.client)
        self.stub.activate()
        self.addCleanup(self.stub.deactivate)
        self.addCleanup(self.stub.assert_no_pending_responses)
        self.store = S3ObjectStorage(self.client, "test-bucket", prefix="archive")
        self.key = "2026-08-14/artifact"
        self.params = {"Bucket": "test-bucket", "Key": "archive/" + self.key}

    def test_metadata_and_streamed_read(self):
        self.stub.add_response("head_object", {"ContentLength": 3}, self.params)
        self.assertEqual(self.store.head(self.key), ObjectInfo(self.key, 3))
        raw = io.BytesIO(b"abc")
        self.stub.add_response("get_object", {"Body": StreamingBody(raw, 3)}, self.params)
        with self.store.open(self.key) as stream:
            self.assertEqual(stream.read(0), b"")
            self.assertEqual(stream.read(1), b"a")
            self.assertEqual(stream.read(), b"bc")
        self.assertTrue(raw.closed)

    def test_version_identifiers_are_not_etags(self):
        self.stub.add_response("head_object", {"ContentLength": 3, "VersionId": "version-a"},
                               self.params)
        self.assertEqual(self.store.head(self.key), ObjectInfo(self.key, 3, "version-a"))
        self.stub.add_response("put_object", {"VersionId": "version-b", "ETag": '"opaque"',
                                              "ServerSideEncryption": "AES256"},
                               {**self.params, "Body": ANY, "ContentLength": 3,
                                "IfNoneMatch": "*", "ServerSideEncryption": "AES256"})
        self.stub.add_response("get_object", {"Body": StreamingBody(io.BytesIO(b"abc"), 3)},
                               self.params)
        self.assertEqual(self.store.put(self.key, io.BytesIO(b"abc")),
                         ObjectInfo(self.key, 3, "version-b"))

    def test_truncated_download_is_not_a_successful_copy(self):
        self.stub.add_response("get_object", {"Body": StreamingBody(io.BytesIO(b"abc"), 4)},
                               self.params)
        with tempfile.TemporaryDirectory() as folder:
            local = LocalObjectStorage(folder)
            with self.assertRaises(IncompleteReadError):
                copy_objects(self.store, local, [self.key])
            self.assertEqual(list(local.list()), [])

    def test_conditional_put_uses_stream_from_current_position(self):
        class NonSeekable:
            def __init__(self):
                self.data = io.BytesIO(b"skip-payload")
                self.data.read(5)

            def read(self, count):
                return self.data.read(count)

        source = NonSeekable()
        # Inspect the actual staged body at the SDK boundary, not only its length.
        real_put = self.client.put_object
        self.stub.add_response("put_object", {"ETag": '"not-a-digest"', "ServerSideEncryption": "AES256"},
                               {**self.params, "Body": ANY, "ContentLength": 7,
                                "IfNoneMatch": "*", "ServerSideEncryption": "AES256"})

        def inspect(**kwargs):
            self.assertEqual(kwargs["Body"].read(), b"payload")
            kwargs["Body"].seek(0)
            return real_put(**kwargs)

        raw = io.BytesIO(b"payload")
        self.stub.add_response("get_object", {"Body": StreamingBody(raw, 7)}, self.params)
        with patch.object(self.client, "put_object", side_effect=inspect), \
                patch("s3_object_storage.COPY_BUFFER", 3):
            self.assertEqual(self.store.put(self.key, source), ObjectInfo(self.key, 7))
        self.assertTrue(raw.closed)
        self.assertFalse(source.data.closed)
        self.stub.add_response("put_object", {"ServerSideEncryption": "AES256"},
                               {**self.params, "Body": ANY, "ContentLength": 0,
                                "IfNoneMatch": "*", "ServerSideEncryption": "AES256"})
        self.stub.add_response("get_object", {"Body": StreamingBody(io.BytesIO(), 0)},
                               self.params)
        self.assertEqual(self.store.put(self.key, io.BytesIO()), ObjectInfo(self.key, 0))

    def test_upload_rejects_corrupted_or_wrong_size_readback(self):
        params = {**self.params, "Body": ANY, "ContentLength": 1,
                  "IfNoneMatch": "*", "ServerSideEncryption": "AES256"}
        for content, error in ((b"y", "SHA-256 mismatch"),
                               (b"", "size mismatch"), (b"xx", "size mismatch")):
            with self.subTest(content=content):
                # Even the correct MD5 ETag for the submitted byte is not proof.
                self.stub.add_response("put_object", {
                    "ETag": '"9dd4e461268c8034f5c8564e155c67a6"',
                    "ServerSideEncryption": "AES256",
                }, params)
                raw = io.BytesIO(content)
                self.stub.add_response("get_object", {
                    "Body": StreamingBody(raw, len(content)),
                }, self.params)
                with self.assertRaisesRegex(ValueError, error):
                    self.store.put(self.key, io.BytesIO(b"x"))
                self.assertTrue(raw.closed)

    def test_upload_rejects_incomplete_or_unavailable_readback(self):
        params = {**self.params, "Body": ANY, "ContentLength": 1,
                  "IfNoneMatch": "*", "ServerSideEncryption": "AES256"}
        self.stub.add_response("put_object", {"ServerSideEncryption": "AES256"}, params)
        streams = [io.BytesIO(b"") for _ in range(3)]
        for raw in streams:
            self.stub.add_response("get_object", {"Body": StreamingBody(raw, 1)}, self.params)
        with patch("s3_object_storage.time.sleep") as sleep:
            with self.assertRaises(IncompleteReadError):
                self.store.put(self.key, io.BytesIO(b"x"))
        self.assertEqual([call.args for call in sleep.call_args_list], [(1,), (2,)])
        self.assertTrue(all(raw.closed for raw in streams))
        for code, status, error in (("NoSuchKey", 404, FileNotFoundError),
                                    ("AccessDenied", 403, ClientError)):
            with self.subTest(code=code):
                self.stub.add_response("put_object", {"ServerSideEncryption": "AES256"}, params)
                self.stub.add_client_error("get_object", code, http_status_code=status,
                                           expected_params=self.params)
                with self.assertRaises(error):
                    self.store.put(self.key, io.BytesIO(b"x"))

    def test_upload_readback_retries_without_republishing(self):
        params = {**self.params, "Body": ANY, "ContentLength": 3,
                  "IfNoneMatch": "*", "ServerSideEncryption": "AES256"}
        self.stub.add_response("put_object", {"ServerSideEncryption": "AES256"}, params)
        broken = io.BytesIO(b"ab")
        intact = io.BytesIO(b"abc")
        for raw in (broken, intact):
            self.stub.add_response("get_object", {"Body": StreamingBody(raw, 3)}, self.params)
        with patch("s3_object_storage.time.sleep") as sleep:
            self.assertEqual(self.store.put(self.key, io.BytesIO(b"abc")),
                             ObjectInfo(self.key, 3))
        sleep.assert_called_once_with(1)
        self.assertTrue(broken.closed and intact.closed)

    def test_replay_readback_retries_without_republishing(self):
        params = {**self.params, "Body": ANY, "ContentLength": 3,
                  "IfNoneMatch": "*", "ServerSideEncryption": "AES256"}
        self.stub.add_client_error("put_object", "PreconditionFailed",
                                   http_status_code=412, expected_params=params)
        for content in (b"ab", b"abc"):
            self.stub.add_response("get_object", {
                "Body": StreamingBody(io.BytesIO(content), 3), "ContentLength": 3,
                "VersionId": "original-version", "ServerSideEncryption": "AES256",
            }, self.params)
        with patch("s3_object_storage.time.sleep") as sleep:
            self.assertEqual(self.store.put_or_verify(self.key, io.BytesIO(b"abc")),
                             ObjectInfo(self.key, 3, "original-version"))
        sleep.assert_called_once_with(1)

    def test_conditional_conflict_and_provider_errors(self):
        params = {**self.params, "Body": ANY, "ContentLength": 1, "IfNoneMatch": "*", "ServerSideEncryption": "AES256"}
        self.stub.add_client_error("put_object", "PreconditionFailed", http_status_code=412,
                                   expected_params=params)
        with self.assertRaises(FileExistsError):
            self.store.put(self.key, io.BytesIO(b"x"))
        for code, status in (("ConditionalRequestConflict", 409), ("NotImplemented", 501),
                             ("AccessDenied", 403), ("ServiceUnavailable", 503)):
            self.stub.add_client_error("put_object", code, http_status_code=status,
                                       expected_params=params)
            with self.assertRaises(ClientError):
                self.store.put(self.key, io.BytesIO(b"x"))

    def test_replay_checks_existing_bytes_encryption_and_version(self):
        params = {**self.params, "Body": ANY, "ContentLength": 3,
                  "IfNoneMatch": "*", "ServerSideEncryption": "AES256"}
        for content, encryption, error in (
                (b"abc", "AES256", None),
                (b"abd", "AES256", "SHA-256 mismatch"),
                (b"ab", "AES256", "size mismatch"),
                (b"abc", "aws:kms", "did not confirm")):
            with self.subTest(content=content, encryption=encryption):
                self.stub.add_client_error("put_object", "PreconditionFailed",
                                           http_status_code=412, expected_params=params)
                raw = io.BytesIO(content)
                self.stub.add_response("get_object", {
                    "Body": StreamingBody(raw, len(content)), "ContentLength": len(content),
                    "VersionId": "original-version", "ServerSideEncryption": encryption,
                }, self.params)
                if error:
                    with self.assertRaisesRegex(ValueError, error):
                        self.store.put_or_verify(self.key, io.BytesIO(b"abc"))
                else:
                    self.assertEqual(self.store.put_or_verify(self.key, io.BytesIO(b"abc")),
                                     ObjectInfo(self.key, 3, "original-version"))
                self.assertTrue(raw.closed)

    def test_multipart_replay_aborts_only_its_upload_and_verifies_existing(self):
        upload = self.expect_multipart_start()
        complete = self.expect_multipart_parts(upload)
        self.stub.add_client_error("complete_multipart_upload", "PreconditionFailed",
                                   http_status_code=412, expected_params=complete)
        self.stub.add_response("abort_multipart_upload", {}, upload)
        payload = b"x" * MIN_PART_BYTES + b"y"
        self.stub.add_response("get_object", {
            "Body": StreamingBody(io.BytesIO(payload), len(payload)),
            "ContentLength": len(payload), "ServerSideEncryption": "AES256",
        }, self.params)
        self.assertEqual(self.multipart_store().put_or_verify(self.key, io.BytesIO(payload)),
                         ObjectInfo(self.key, len(payload)))

    def test_missing_encryption_confirmation_fails_closed(self):
        params = {**self.params, "Body": ANY, "ContentLength": 1,
                  "IfNoneMatch": "*", "ServerSideEncryption": "AES256"}
        for response in ({}, {"ServerSideEncryption": "aws:kms"}):
            self.stub.add_response("put_object", response, params)
            with self.assertRaisesRegex(ValueError, "did not confirm"):
                self.store.put(self.key, io.BytesIO(b"x"))

    def test_transport_validation(self):
        for endpoint, verify, error in (
                ("http://s3.example.test", True, "HTTPS"),
                ("https://s3.example.test", False, "certificate")):
            insecure = boto3.client("s3", region_name="us-east-1",
                                    endpoint_url=endpoint, verify=verify,
                                    aws_access_key_id="synthetic",
                                    aws_secret_access_key="synthetic")
            self.addCleanup(insecure.close)
            with self.assertRaisesRegex(ValueError, error):
                S3ObjectStorage(insecure, "test-bucket")
        _require_encrypted_transport(AWSRequest(url="https://s3.example.test/?list-type=2"))
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            self.client.meta.events.emit(
                "before-send.s3.ListObjectsV2",
                request=AWSRequest(url="http://s3.example.test/?list-type=2"),
            )

    def test_missing_and_denied_are_distinct(self):
        for name, method, missing in (("head_object", self.store.head, "404"),
                                      ("get_object", self.store.open, "NoSuchKey")):
            self.stub.add_client_error(name, missing, http_status_code=404,
                                       expected_params=self.params)
            with self.assertRaises(FileNotFoundError):
                method(self.key)
            for code, status in (("AccessDenied", 403), ("NoSuchBucket", 404)):
                self.stub.add_client_error(name, code, http_status_code=status,
                                           expected_params=self.params)
                with self.assertRaises(ClientError):
                    method(self.key)

    def test_paginated_literal_prefix_and_namespace(self):
        params = {"Bucket": "test-bucket", "Prefix": "archive/2026-08"}
        self.stub.add_response("list_objects_v2", {
            "IsTruncated": True, "NextContinuationToken": "opaque",
            "Contents": [{"Key": "archive/" + self.key, "Size": 3}],
        }, params)
        self.stub.add_response("list_objects_v2", {
            "IsTruncated": False, "Contents": [{"Key": "archive/2026-08-15/other", "Size": 0}],
        }, {**params, "ContinuationToken": "opaque"})
        self.assertEqual(list(self.store.list("2026-08")), [
            ObjectInfo(self.key, 3), ObjectInfo("2026-08-15/other", 0)])
        self.stub.add_response("list_objects_v2", {"IsTruncated": False},
                               {"Bucket": "test-bucket", "Prefix": "archive/"})
        self.assertEqual(list(self.store.list()), [])
        self.stub.add_client_error("list_objects_v2", "AccessDenied", http_status_code=403,
                                   expected_params=params)
        with self.assertRaises(ClientError):
            list(self.store.list("2026-08"))

    def test_invalid_keys_and_source_fail_before_request(self):
        for key in ("", "../outside", "/absolute", "a//b", "a\\b", "a/.", ".object-stage-x"):
            with self.subTest(key=key):
                for method in (self.store.head, self.store.open):
                    with self.assertRaises(ValueError):
                        method(key)
                with self.assertRaises(ValueError):
                    self.store.put(key, io.BytesIO(b"x"))
        with self.assertRaises(ValueError):
            list(self.store.list("../"))
        with self.assertRaises(ValueError):
            S3ObjectStorage(self.client, "test-bucket", prefix="../")
        limited = S3ObjectStorage(self.client, "test-bucket", max_object_bytes=1)
        with self.assertRaises(ValueError):
            limited.put(self.key, io.BytesIO(b"xx"))

        class Broken:
            def read(self, size):
                raise OSError("broken input")

        with self.assertRaises(OSError):
            self.store.put(self.key, Broken())

    def multipart_store(self, **kwargs):
        return S3ObjectStorage(
            self.client, "test-bucket", prefix="archive",
            max_put_bytes=MIN_PART_BYTES, part_bytes=MIN_PART_BYTES, **kwargs,
        )

    def expect_multipart_start(self, encryption="AES256"):
        self.stub.add_response("create_multipart_upload",
                               {"UploadId": "upload", "ServerSideEncryption": encryption},
                               {**self.params, "ServerSideEncryption": "AES256"})
        return {**self.params, "UploadId": "upload"}

    def expect_multipart_parts(self, upload):
        parts = []
        for number, data in enumerate((b"x" * MIN_PART_BYTES, b"y"), 1):
            etag = f'"part-{number}"'
            self.stub.add_response("upload_part", {"ETag": etag},
                                   {**upload, "PartNumber": number, "Body": data,
                                    "ContentLength": len(data)})
            parts.append({"PartNumber": number, "ETag": etag})
        return {**upload, "MultipartUpload": {"Parts": parts}, "IfNoneMatch": "*"}

    def test_multipart_boundary_and_nonseekable_stream(self):
        store = self.multipart_store()
        self.stub.add_response("put_object", {"ServerSideEncryption": "AES256"},
                               {**self.params, "Body": ANY, "ContentLength": MIN_PART_BYTES,
                                "IfNoneMatch": "*", "ServerSideEncryption": "AES256"})
        self.stub.add_response("get_object", {
            "Body": StreamingBody(io.BytesIO(b"x" * MIN_PART_BYTES), MIN_PART_BYTES),
        }, self.params)
        self.assertEqual(store.put(self.key, io.BytesIO(b"x" * MIN_PART_BYTES)),
                         ObjectInfo(self.key, MIN_PART_BYTES))
        upload = self.expect_multipart_start()
        complete = self.expect_multipart_parts(upload)
        self.stub.add_response("complete_multipart_upload",
                               {"ServerSideEncryption": "AES256"}, complete)
        self.stub.add_response("get_object", {
            "Body": StreamingBody(io.BytesIO(b"x" * MIN_PART_BYTES + b"y"), MIN_PART_BYTES + 1),
        }, self.params)

        class Source:
            def __init__(self):
                self.data = io.BytesIO(b"x" * MIN_PART_BYTES + b"y")

            def read(self, count):
                if count > 1024 * 1024:
                    raise AssertionError("Unbounded source read")
                return self.data.read(min(count, 65536))

        self.assertEqual(store.put(self.key, Source()), ObjectInfo(self.key, MIN_PART_BYTES + 1))

    def test_multipart_completion_conflicts_abort_without_overwrite(self):
        for code, status, error in (("PreconditionFailed", 412, FileExistsError),
                                    ("ConditionalRequestConflict", 409, ClientError),
                                    ("NotImplemented", 501, ClientError)):
            with self.subTest(code=code):
                upload = self.expect_multipart_start()
                complete = self.expect_multipart_parts(upload)
                self.stub.add_client_error("complete_multipart_upload", code,
                                           http_status_code=status, expected_params=complete)
                self.stub.add_response("abort_multipart_upload", {}, upload)
                with self.assertRaises(error):
                    self.multipart_store().put(self.key, io.BytesIO(b"x" * MIN_PART_BYTES + b"y"))

    def test_multipart_part_failure_preserves_error_even_if_abort_fails(self):
        upload = self.expect_multipart_start()
        self.stub.add_client_error("upload_part", "ServiceUnavailable", http_status_code=503,
                                   expected_params={**upload, "PartNumber": 1, "Body": ANY,
                                                    "ContentLength": MIN_PART_BYTES})
        self.stub.add_client_error("abort_multipart_upload", "AccessDenied", http_status_code=403,
                                   expected_params=upload)
        with self.assertLogs("s3_object_storage", level="WARNING"):
            with self.assertRaises(ClientError) as error:
                self.multipart_store().put(self.key, io.BytesIO(b"x" * MIN_PART_BYTES + b"y"))
        self.assertEqual(error.exception.response["Error"]["Code"], "ServiceUnavailable")

    def test_multipart_encryption_confirmation(self):
        upload = self.expect_multipart_start("aws:kms")
        self.stub.add_response("abort_multipart_upload", {}, upload)
        with self.assertRaisesRegex(ValueError, "did not confirm"):
            self.multipart_store().put(self.key, io.BytesIO(b"x" * MIN_PART_BYTES + b"y"))
        upload = self.expect_multipart_start()
        complete = self.expect_multipart_parts(upload)
        self.stub.add_response("complete_multipart_upload", {}, complete)
        # Completion may already have published; never delete or retry it.
        with self.assertRaisesRegex(ValueError, "did not confirm"):
            self.multipart_store().put(self.key, io.BytesIO(b"x" * MIN_PART_BYTES + b"y"))

    def test_multipart_input_and_size_limits_before_network(self):
        for kwargs in ({"part_bytes": MIN_PART_BYTES - 1}, {"part_bytes": 65 * 1024 * 1024},
                       {"max_object_bytes": -1}, {"max_object_bytes": 10_001 * 64 * 1024 * 1024}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                S3ObjectStorage(self.client, "test-bucket", **kwargs)
        with self.assertRaisesRegex(ValueError, "size limit"):
            self.multipart_store(max_object_bytes=MIN_PART_BYTES).put(
                self.key, io.BytesIO(b"x" * MIN_PART_BYTES + b"y"),
            )

        class Broken:
            def __init__(self):
                self.data = io.BytesIO(b"x" * (MIN_PART_BYTES + 1))

            def read(self, size):
                chunk = self.data.read(size)
                if not chunk:
                    raise OSError("source truncated")
                return chunk

        with self.assertRaisesRegex(OSError, "source truncated"):
            self.multipart_store().put(self.key, Broken())

    def test_multipart_readback_rejects_same_size_corruption(self):
        upload = self.expect_multipart_start()
        complete = self.expect_multipart_parts(upload)
        self.stub.add_response("complete_multipart_upload",
                               {"ServerSideEncryption": "AES256"}, complete)
        raw = io.BytesIO(b"x" * MIN_PART_BYTES + b"z")
        self.stub.add_response("get_object", {
            "Body": StreamingBody(raw, MIN_PART_BYTES + 1),
        }, self.params)
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            self.multipart_store().put(self.key, io.BytesIO(b"x" * MIN_PART_BYTES + b"y"))
        self.assertTrue(raw.closed)

    def test_connection_configuration(self):
        with patch("boto3.client", return_value=self.client) as factory:
            store = S3ObjectStorage.connect("test-bucket", endpoint_url="https://s3.example.test",
                                            region_name="auto", prefix="archive/")
            self.assertIs(store.client, self.client)
            kwargs = factory.call_args.kwargs
            self.assertEqual(kwargs["region_name"], "auto")
            self.assertEqual(kwargs["config"].s3["addressing_style"], "path")
            self.assertEqual(kwargs["config"].retries,
                             {"mode": "standard", "total_max_attempts": 3})
            self.assertEqual(kwargs["config"].request_checksum_calculation, "when_required")
            self.assertNotIn("aws_access_key_id", kwargs)
            self.assertIs(kwargs["verify"], True)
            self.assertTrue(kwargs["config"].ignore_configured_endpoint_urls)
        for endpoint in ("http://example.test", "https://user:pass@example.test",
                         "https://example.test?token=x"):
            with self.assertRaises(ValueError):
                S3ObjectStorage.connect("test-bucket", endpoint_url=endpoint)
