"""Exercise archive storage over real HTTPS against a disposable S3 emulator."""

import io
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from uuid import uuid4

import boto3
from botocore.config import Config
from moto.server import DomainDispatcherApplication, create_backend_app
from werkzeug.serving import make_server

from tools.object.storage import LocalObjectStorage, copy_objects
from tools.s3_object_storage import MIN_PART_BYTES, S3ObjectStorage


class S3StorageIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cert = Path(temporary.name) / "cert.pem"
        key = Path(temporary.name) / "key.pem"
        subprocess.run([
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-days", "1", "-subj", "/CN=127.0.0.1",
            "-addext", "subjectAltName=IP:127.0.0.1",
            "-keyout", str(key), "-out", str(cert),
        ], check=True, capture_output=True)
        app = DomainDispatcherApplication(create_backend_app)
        server = make_server("127.0.0.1", 0, app, threaded=True,
                             ssl_context=(str(cert), str(key)))
        cls.addClassCleanup(server.server_close)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()

        def stop():
            server.shutdown()
            worker.join(timeout=5)

        cls.addClassCleanup(stop)
        cls.endpoint = f"https://127.0.0.1:{server.server_port}"
        cls.certificate = str(cert)

    def setUp(self):
        self.client = boto3.session.Session(
            aws_access_key_id="archive-test-only",
            aws_secret_access_key="archive-test-only",
            region_name="us-east-1",
        ).client(
            "s3", endpoint_url=self.endpoint, verify=self.certificate,
            config=Config(
                s3={"addressing_style": "path"},
                proxies={}, ignore_configured_endpoint_urls=True,
                connect_timeout=5, read_timeout=10,
                retries={"total_max_attempts": 1, "mode": "standard"},
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )
        self.addCleanup(self.client.close)
        self.bucket = "archive-test-" + uuid4().hex
        self.client.create_bucket(Bucket=self.bucket)
        self.client.put_bucket_versioning(
            Bucket=self.bucket, VersioningConfiguration={"Status": "Enabled"},
        )
        self.store = S3ObjectStorage(self.client, self.bucket, prefix="archive")

    def test_roundtrip_and_paginated_namespace(self):
        with tempfile.TemporaryDirectory() as source, tempfile.TemporaryDirectory() as target:
            local = LocalObjectStorage(source)
            restored = LocalObjectStorage(target)
            payloads = {
                "2026-05-01/artifact": b"\x00\xff" * 4096,
                "2026-05-01/manifest": b"metadata",
                "2026-05-01/empty": b"",
                "2026-08-14/artifact": b"other reset",
            }
            for key, payload in payloads.items():
                local.put(key, io.BytesIO(payload))
            copy_objects(local, self.store, payloads)
            self.client.put_object(
                Bucket=self.bucket, Key="outside/2026-05-01/artifact", Body=b"outside",
            )

            # Force multiple real ListObjectsV2 requests without generating
            # thousands of objects. The SDK still handles continuation tokens.
            def limit_page(params, **kwargs):
                params.setdefault("MaxKeys", 2)

            self.client.meta.events.register(
                "before-parameter-build.s3.ListObjectsV2", limit_page,
            )
            pages = []

            def record_page(parsed, **kwargs):
                pages.append(parsed["IsTruncated"])

            self.client.meta.events.register("after-call.s3.ListObjectsV2", record_page)
            entries = list(self.store.list())
            self.assertEqual({entry.key: entry.size_bytes for entry in entries},
                             {key: len(data) for key, data in payloads.items()})
            self.assertIn(True, pages)
            self.assertFalse(pages[-1])
            self.assertEqual({entry.key for entry in self.store.list("2026-05-01/")},
                             {key for key in payloads if key.startswith("2026-05-01/")})
            copy_objects(self.store, restored, (entry.key for entry in entries))
            for key, payload in payloads.items():
                self.assertEqual(self.store.head(key).size_bytes, len(payload))
                with restored.open(key) as stream:
                    self.assertEqual(stream.read(), payload)
            for method in (self.store.open, self.store.head):
                with self.assertRaises(FileNotFoundError):
                    method("2026-05-01/missing")

    def test_conditional_single_put_and_versioned_replay(self):
        key = "reset/immutable"
        payload = b"original"
        first = self.store.put(key, io.BytesIO(payload))
        self.assertTrue(first.version_id)
        self.assertEqual(self.store.head(key), first)
        with self.assertRaises(FileExistsError):
            self.store.put(key, io.BytesIO(b"replaced"))
        self.assertEqual(self.store.put_or_verify(key, io.BytesIO(payload)), first)
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            self.store.put_or_verify(key, io.BytesIO(b"replaced"))
        with self.store.open(key) as stream:
            self.assertEqual(stream.read(3), b"ori")
            self.assertEqual(stream.read(), b"ginal")
        remote_key = "archive/" + key
        head = self.client.head_object(Bucket=self.bucket, Key=remote_key)
        self.assertEqual(head["ServerSideEncryption"], "AES256")
        versions = self.client.list_object_versions(Bucket=self.bucket, Prefix=remote_key)
        self.assertEqual([version["VersionId"] for version in versions["Versions"]],
                         [first.version_id])

    def test_multipart_publication(self):
        store = S3ObjectStorage(self.client, self.bucket, prefix="archive",
                                max_put_bytes=MIN_PART_BYTES, part_bytes=MIN_PART_BYTES)
        key = "reset/multipart"
        payload = b"\x00\xff" * (MIN_PART_BYTES // 2) + b"tail"
        info = store.put(key, io.BytesIO(payload))
        self.assertEqual(info.size_bytes, len(payload))
        self.assertEqual(store.head(key), info)
        with store.open(key) as stream:
            self.assertEqual(stream.read(), payload)
        head = self.client.head_object(Bucket=self.bucket, Key="archive/" + key)
        self.assertEqual(head["ServerSideEncryption"], "AES256")
        pending = self.client.list_multipart_uploads(Bucket=self.bucket)
        self.assertFalse(pending.get("Uploads"))


if __name__ == "__main__":
    unittest.main()
