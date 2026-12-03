"""Network-free tests for collection and archive reporting."""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import testnet_archive as archive

RESET = "2026-08-14"
KEY = "FFFFFFFF--0-15/FFFFFFFD--2-3.xdr.zst"


class Response(io.BytesIO):
    def __init__(self, content, headers=None):
        super().__init__(content)
        self.headers = headers or {}


class ArchiveTest(unittest.TestCase):
    def test_key_parsing(self):
        self.assertEqual(archive.object_key(RESET, KEY)[1:], (2, 3))
        self.assertEqual(archive.object_key(RESET, "FFFFFFFD--2.xdr.zstd")[1:], (2, 2))
        for key in ("../bad", "FFFFFFFC--2.xdr.zst", "FFFFFFFF--0-2/FFFFFFFD--2-3.xdr.zst"):
            with self.assertRaises(ValueError):
                archive.object_key(RESET, key)

    def test_paginated_listing(self):
        xml = f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><IsTruncated>true</IsTruncated><NextContinuationToken>abc</NextContinuationToken><Contents><Key>{archive.PREFIX}{RESET}/{KEY}</Key><Size>10</Size></Contents></ListBucketResult>'
        result = archive.list_page(RESET, opener=lambda url: Response(xml.encode()))
        self.assertEqual(result["entries"][0]["key"], KEY)
        self.assertEqual(result["next_token"], "abc")

    def test_reset_listing(self):
        xml = f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><CommonPrefixes><Prefix>{archive.PREFIX}{RESET}/</Prefix></CommonPrefixes></ListBucketResult>'
        self.assertEqual(archive.list_page(opener=lambda url: Response(xml.encode()))["entries"], [{"reset_date": RESET}])

    def test_collection_and_audit(self):
        with tempfile.TemporaryDirectory() as root:
            result = archive.collect(RESET, KEY, root, 10, lambda url: Response(b"abc", {"Content-Length": "3"}))
            self.assertEqual(len(result["manifest_sha256"]), 64)
            self.assertEqual(archive.audit(root)["resets"][RESET]["ranges"], [[2, 3]])
            with self.assertRaises(FileExistsError):
                archive.collect(RESET, KEY, root, 10, lambda url: Response(b"abc"))
            Path(result["artifact"]).write_bytes(b"abd")
            self.assertEqual(archive.audit(root)["failed"], 1)

    def test_failed_collection_cleans_up(self):
        with tempfile.TemporaryDirectory() as root:
            for response in (Response(b"abc", {"Content-Length": "4"}), Response(b"123456"),
                             Response(b"abc", {"x-amz-meta-start-ledger": "4"})):
                with self.assertRaises(ValueError):
                    archive.collect(RESET, KEY, root, 5, lambda url: response)
                self.assertEqual(list(Path(root).rglob("*.backup")), [])

    def test_coverage_does_not_double_count_or_merge_resets(self):
        self.assertEqual(archive.coverage([(8, 10), (2, 4), (3, 5), (11, 11)]),
                         {"ranges": [[2, 5], [8, 11]], "internal_gaps": [[6, 7]], "recorded_ledger_count": 8})

    def test_audit_refuses_unsafe_artifact_path(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "bad.backref.json"
            path.write_text(json.dumps({"artifact_name": "../secret"}))
            self.assertEqual(archive.audit(root)["failed"], 1)
