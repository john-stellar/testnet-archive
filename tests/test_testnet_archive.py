"""Network-free tests for collection and archive reporting."""
import hashlib
import io
import json
import struct
import urllib.error

import zstandard
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import testnet_archive as archive

RESET = "2026-08-14"
KEY = "FFFFFFFF--0-15/FFFFFFFD--2-3.xdr.zst"
def ledger_record(sequence, version=0):
    # Minimal wire-format records with empty transaction/metadata vectors.
    # Synthetic XDR, not actual consensus history.
    history = (
        bytes(32)  # LedgerHeaderHistoryEntry.hash
        + struct.pack(">I", 23)  # ledgerVersion
        + bytes(32)  # previousLedgerHash
        + bytes(32 + 8 + 4 + 4)  # StellarValue, empty upgrades, basic ext
        + bytes(32 + 32)  # result and bucket hashes
        + struct.pack(">I", sequence)
        + bytes(8 + 8 + 4 + 8 + 4 + 4 + 4 + 4 * 32 + 4)  # header remainder
        + bytes(4)  # history entry extension
    )
    if version == 0:
        return struct.pack(">i", version) + history + bytes(32 + 4 + 3 * 4)
    return (
        struct.pack(">ii", version, 0) + history
        + struct.pack(">i", 1) + bytes(32 + 4)  # generalized transaction set
        + bytes(3 * 4 + 8 + 4)  # processing vectors, state size, evicted keys
        + (bytes(4) if version == 1 else b"")
    )


BATCH = struct.pack(">III", 2, 3, 2) + ledger_record(2) + ledger_record(3, 2)
PAYLOAD = zstandard.ZstdCompressor().compress(BATCH)


class Response(io.BytesIO):
    def __init__(self, content, headers=None):
        super().__init__(content)
        self.headers = {"Content-Length": str(len(content)), **(headers or {})}


class ArchiveTest(unittest.TestCase):
    def test_full_record_decoding(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                raw = ledger_record(2, version)
                records = list(archive.iter_ledger_close_meta(
                    struct.pack(">III", 2, 2, 1) + raw, 2, 2))
                self.assertEqual(len(records), 1)
                record = records[0]
                self.assertEqual(record.v, version)
                self.assertEqual(getattr(record, f"v{version}").ledger_header.header.ledger_seq.uint32, 2)
                self.assertEqual(record.to_xdr_bytes(), raw)

    def test_rejects_invalid_individual_records(self):
        invalid = (
            struct.pack(">IIIII", 2, 3, 2, 0, 0),
            BATCH[:-4],
            BATCH + bytes(4),
            struct.pack(">IIIi", 2, 3, 2, 99) + ledger_record(3),
            struct.pack(">III", 2, 3, 2) + ledger_record(2),
        )
        for batch in invalid:
            with self.subTest(size=len(batch)), tempfile.TemporaryDirectory() as root:
                payload = zstandard.ZstdCompressor().compress(batch)
                with self.assertRaises(ValueError):
                    archive.collect(RESET, KEY, root, 1024, lambda url: Response(payload))
                self.assertEqual(list(Path(root).rglob("*.backup")), [])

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
            result = archive.collect(RESET, KEY, root, 1024, lambda url: Response(PAYLOAD))
            self.assertEqual(len(result["manifest_sha256"]), 64)
            manifest = json.loads(Path(result["manifest"]).read_text())
            self.assertIn("all LedgerCloseMeta", manifest["ingestion"]["validation"])
            self.assertEqual(archive.audit(root)["resets"][RESET]["ranges"], [[2, 3]])
            with self.assertRaises(FileExistsError):
                archive.collect(RESET, KEY, root, 1024, lambda url: Response(PAYLOAD))
            Path(result["artifact"]).write_bytes(b"abd")
            self.assertEqual(archive.audit(root)["failed"], 1)

    def test_failed_collection_cleans_up(self):
        with tempfile.TemporaryDirectory() as root:
            for content, headers, limit in (
                (b"abc", {"Content-Length": "4"}, 5),
                (b"123456", {}, 5),
                (PAYLOAD, {"x-amz-meta-start-ledger": "4"}, 1024),
            ):
                with self.assertRaises(ValueError):
                    archive.collect(RESET, KEY, root, limit,
                                    lambda url: Response(content, headers), attempts=1)
                self.assertEqual(list(Path(root).rglob("*.backup")), [])

    def test_coverage_does_not_double_count_or_merge_resets(self):
        self.assertEqual(archive.coverage([(8, 10), (2, 4), (3, 5), (11, 11)]),
                         {"ranges": [[2, 5], [8, 11]], "internal_gaps": [[6, 7]], "recorded_ledger_count": 8})

    def test_audit_refuses_unsafe_artifact_path(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "bad.backref.json"
            path.write_text(json.dumps({"artifact_name": "../secret"}))
            self.assertEqual(archive.audit(root)["failed"], 1)

    def test_retry_starts_from_zero(self):
        with tempfile.TemporaryDirectory() as root:
            responses = iter([Response(PAYLOAD[:-1], {"Content-Length": str(len(PAYLOAD))}),
                              Response(PAYLOAD)])
            waits = []
            result = archive.collect(RESET, KEY, root, 1024, lambda url: next(responses),
                                     sleep=waits.append)
            self.assertEqual(len(waits), 1)
            self.assertEqual(Path(result["artifact"]).read_bytes(), PAYLOAD)
            self.assertEqual(result["artifact_sha256"], hashlib.sha256(PAYLOAD).hexdigest())

    def test_permanent_http_error_does_not_retry(self):
        calls = []
        def fail(url):
            calls.append(url)
            raise urllib.error.HTTPError(url, 404, "Not found", {}, None)
        with self.assertRaises(urllib.error.HTTPError):
            archive.list_page(RESET, opener=fail, sleep=lambda delay: None)
        self.assertEqual(len(calls), 1)

    def test_payload_validation_and_limits(self):
        bad_header = zstandard.ZstdCompressor().compress(struct.pack(">IIIII", 2, 4, 3, 0, 0))
        for payload in (b"not zstd", PAYLOAD[:-1], PAYLOAD + b"junk", bad_header):
            with self.subTest(payload=payload), tempfile.TemporaryDirectory() as root:
                with self.assertRaises(ValueError):
                    archive.collect(RESET, KEY, root, 1024, lambda url: Response(payload))
                self.assertEqual(list(Path(root).rglob("*.backup")), [])
                self.assertEqual(list(Path(root).rglob("*.lock")), [])
                self.assertEqual(list(Path(root).rglob("*.partial-*")), [])
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(ValueError, "decoded data exceeds limit"):
                archive.collect(RESET, KEY, root, 1024, lambda url: Response(PAYLOAD),
                                max_decoded_bytes=12)

    def test_pin_mismatch_prevents_publication(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(ValueError, "independent SHA-256"):
                archive.collect(RESET, KEY, root, 1024, lambda url: Response(PAYLOAD),
                                expected_sha256="0" * 64)
            self.assertEqual(list(Path(root).rglob("*.backup")), [])

    def test_http_partial_and_encoding_rejected(self):
        for headers in ({"Content-Range": "bytes 0-1/4"}, {"Content-Encoding": "gzip"},
                        {"Content-Length": "0"}):
            with tempfile.TemporaryDirectory() as root:
                with self.assertRaises(ValueError):
                    archive.collect(RESET, KEY, root, 1024, lambda url: Response(PAYLOAD, headers))

    def test_symlinked_reset_directory_rejected(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as outside:
            (Path(root) / RESET).symlink_to(outside, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "unsafe archive directory"):
                archive.collect(RESET, KEY, root, 1024, lambda url: Response(PAYLOAD))
            self.assertEqual(list(Path(outside).iterdir()), [])

    def test_listing_rejects_dtd_and_repeated_token(self):
        for xml in ('<!DOCTYPE foo [<!ENTITY bar "x">]><foo/>',
                    '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><IsTruncated>true</IsTruncated><NextContinuationToken>abc</NextContinuationToken></ListBucketResult>'):
            with self.assertRaises(ValueError):
                archive.list_page(RESET, token="abc", opener=lambda url: Response(xml.encode()))

    def test_audit_reports_orphan_and_ignores_staging(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / "missing.backup").mkdir()
            stage = Path(root) / ".interrupted.partial-123"
            stage.mkdir()
            (stage / "incomplete.backref.json").write_text("broken")
            report = archive.audit(root)
            self.assertEqual(report["failed"], 1)
            self.assertIn("lacks its manifest", report["results"][0]["error"])
