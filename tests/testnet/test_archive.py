"""Network-free tests for collection and archive reporting."""
import hashlib
import io
import json
import struct
import urllib.error
import urllib.parse

import zstandard
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import testnet_archive as archive

RESET = "2026-08-14"
KEY = "FFFFFFFF--0-15/FFFFFFFD--2-3.xdr.zst"
# Synthetic batch header + placeholder discriminants; NOT genuine ledger records.
PAYLOAD = zstandard.ZstdCompressor().compress(struct.pack(">IIIII", 2, 3, 2, 0, 0))


class Response(io.BytesIO):
    def __init__(self, content, headers=None):
        super().__init__(content)
        self.headers = {"Content-Length": str(len(content)), **(headers or {})}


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

    def test_all_resets_follows_pages_and_sorts_dates(self):
        def page(dates, token=None):
            prefixes = "".join(
                f"<CommonPrefixes><Prefix>{archive.PREFIX}{date}/</Prefix></CommonPrefixes>"
                for date in dates
            )
            continuation = f"<NextContinuationToken>{token}</NextContinuationToken>" if token else ""
            return Response(
                (f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                 f'<IsTruncated>{str(bool(token)).lower()}</IsTruncated>'
                 f'{prefixes}{continuation}</ListBucketResult>').encode()
            )

        pages = iter([page(["2026-08-14", "not-a-date"], "a+b/="),
                      page([], "second"), page(["2025-12-01"])])
        calls = []

        def opener(url):
            calls.append(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query))
            return next(pages)

        self.assertEqual(archive.list_resets(limit=2, opener=opener), {
            "reset_date": None,
            "entries": [{"reset_date": "2025-12-01"}, {"reset_date": "2026-08-14"}],
            "next_token": None,
        })
        self.assertNotIn("continuation-token", calls[0])
        self.assertEqual(calls[1]["continuation-token"], ["a+b/="])
        self.assertEqual(calls[2]["continuation-token"], ["second"])
        for params in calls:
            self.assertEqual(params["prefix"], [archive.PREFIX])
            self.assertEqual(params["delimiter"], ["/"])
            self.assertEqual(params["max-keys"], ["2"])

    def test_all_resets_rejects_incomplete_or_repeated_pages(self):
        def page(date="", token=None, truncated=True):
            prefix = (f"<CommonPrefixes><Prefix>{archive.PREFIX}{date}/</Prefix></CommonPrefixes>"
                      if date else "")
            continuation = f"<NextContinuationToken>{token}</NextContinuationToken>" if token else ""
            return Response(
                (f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                 f'<IsTruncated>{str(truncated).lower()}</IsTruncated>'
                 f'{prefix}{continuation}</ListBucketResult>').encode()
            )

        for pages in (
            [page(RESET, "a"), page(token="b"), page(token="a")],
            [page(RESET, "a"), page(RESET, truncated=False)],
            [page(RESET, "a"), page()],
            [page(RESET, "a"), page(token="b", truncated=False)],
        ):
            with self.subTest(pages=pages), self.assertRaises(ValueError):
                responses = iter(pages)
                archive.list_resets(opener=lambda url: next(responses))

    def test_collection_and_audit(self):
        with tempfile.TemporaryDirectory() as root:
            result = archive.collect(RESET, KEY, root, 1024, lambda url: Response(PAYLOAD))
            self.assertEqual(len(result["manifest_sha256"]), 64)
            self.assertEqual(archive.audit(root)["resets"][RESET]["ranges"], [[2, 3]])
            with self.assertRaises(FileExistsError):
                archive.collect(RESET, KEY, root, 1024, lambda url: Response(PAYLOAD))
            Path(result["artifact"]).write_bytes(b"abd")
            self.assertEqual(archive.audit(root)["failed"], 1)

    def test_reset_paths_preserve_same_key_without_overwriting(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            for key in (KEY, "FFFFFFFD--2-3.xdr.zst"):
                for reset in (RESET, "2026-11-13"):
                    result = archive.collect(reset, key, root, 1024,
                                             lambda url: Response(PAYLOAD))
                    name = Path(key).name
                    folder = root / reset / Path(key).parent / (name + ".backup")
                    self.assertEqual(Path(result["artifact"]), folder / name)
                    self.assertEqual(Path(result["manifest"]), folder / (name + ".backref.json"))
                    original = Path(result["manifest"]).read_bytes()
                    with self.assertRaises(FileExistsError):
                        archive.collect(reset, key, root, 1024,
                                        lambda url: self.fail("existing backup must not be fetched"))
                    self.assertEqual(Path(result["manifest"]).read_bytes(), original)
                    self.assertEqual(Path(result["artifact"]).read_bytes(), PAYLOAD)
            report = archive.audit(root)
            self.assertEqual(report["failed"], 0)
            self.assertEqual(set(report["resets"]), {RESET, "2026-11-13"})
            self.assertEqual(len(report["results"]), 4)

    def test_audit_rejects_misplaced_or_relabelled_backups(self):
        for change in ("move", "reset", "source", "range", "rename"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as root:
                root = Path(root)
                result = archive.collect(RESET, KEY, root, 1024,
                                         lambda url: Response(PAYLOAD))
                manifest = Path(result["manifest"])
                record = json.loads(manifest.read_text())
                other = "2026-11-13"
                if change == "move":
                    (root / RESET).rename(root / other)
                elif change == "rename":
                    manifest.rename(manifest.with_name("other.backref.json"))
                else:
                    if change == "reset":
                        record["reset_date"] = other
                    elif change == "source":
                        record["source_uri"] = record["source_uri"].replace(RESET, other)
                    else:
                        record["ledger_range"]["last"] = 4
                    manifest.write_text(json.dumps(record))
                report = archive.audit(root)
                self.assertGreaterEqual(report["failed"], 1)
                self.assertEqual(report["resets"], {})
                self.assertTrue(any("storage path" in row.get("error", "")
                                    for row in report["results"]))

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
                calls, waits = [], []

                def opener(url):
                    calls.append(url)
                    return Response(payload)

                with self.assertRaises(ValueError):
                    archive.collect(RESET, KEY, root, 1024, opener, sleep=waits.append)
                self.assertEqual(len(calls), 1)
                self.assertEqual(waits, [])
                self.assertEqual(list(Path(root).rglob("*.backup")), [])
                self.assertEqual(list(Path(root).rglob("*.lock")), [])
                self.assertEqual(list(Path(root).rglob("*.partial-*")), [])
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(ValueError, "decoded data exceeds limit"):
                archive.collect(RESET, KEY, root, 1024, lambda url: Response(PAYLOAD),
                                max_decoded_bytes=12)

    def test_historical_compression_metadata(self):
        for value in ("zst", "zstd", "ZSTD", "zstandard", "Zstandard"):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as root:
                result = archive.collect(RESET, KEY, root, 1024,
                                         lambda url: Response(PAYLOAD, {"x-amz-meta-compression-type": value}))
                manifest = json.loads(Path(result["manifest"]).read_text())
                self.assertEqual(manifest["ingestion"]["source_headers"]["x-amz-meta-compression-type"], value)
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(ValueError, "compression-type"):
                archive.collect(RESET, KEY, root, 1024,
                                lambda url: Response(PAYLOAD, {"x-amz-meta-compression-type": "gzip"}))

    def test_pin_mismatch_prevents_publication(self):
        with tempfile.TemporaryDirectory() as root:
            calls, waits = [], []

            def opener(url):
                calls.append(url)
                return Response(PAYLOAD)

            with self.assertRaisesRegex(ValueError, "independent SHA-256"):
                archive.collect(RESET, KEY, root, 1024, opener,
                                expected_sha256="0" * 64, sleep=waits.append)
            self.assertEqual(len(calls), 1)
            self.assertEqual(waits, [])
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
