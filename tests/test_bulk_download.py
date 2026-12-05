"""Offline regression coverage for resumable bulk collection."""

import importlib.util
import io
import struct
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest.mock import patch

import zstandard

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
spec = importlib.util.spec_from_file_location(
    "bulk_download", Path(__file__).resolve().parents[1] / "tools" / "bulk-download.py")
bulk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bulk)
archive = bulk.archive

RESET = "2026-08-14"
OTHER = "2026-11-13"
KEYS = ["FFFFFFFD--2.xdr.zst", "FFFFFFFC--3.xdr.zst"]
PAYLOADS = {key: zstandard.ZstdCompressor().compress(struct.pack(">IIII", seq, seq, 1, 0))
            for key, seq in zip(KEYS, (2, 3))}


class Response(io.BytesIO):
    def __init__(self, content, length=None):
        super().__init__(content)
        self.headers = {"Content-Length": str(len(content) if length is None else length)}


class Source:
    def __init__(self):
        self.requests = []
        self.fail = None
        self.short = None

    def __call__(self, url):
        parsed = urllib.parse.urlsplit(url)
        if parsed.query:
            query = urllib.parse.parse_qs(parsed.query)
            prefix = query["prefix"][0]
            if prefix == archive.PREFIX:
                body = "".join(f"<CommonPrefixes><Prefix>{prefix}{date}/</Prefix></CommonPrefixes>"
                               for date in (OTHER, RESET))
                tail = "<IsTruncated>false</IsTruncated>"
            else:
                second = "continuation-token" in query
                key = KEYS[1 if second else 0]
                body = (f"<Contents><Key>{prefix}{key}</Key>"
                        f"<Size>{len(PAYLOADS[key])}</Size></Contents>")
                tail = ("<IsTruncated>false</IsTruncated>" if second else
                        "<IsTruncated>true</IsTruncated><NextContinuationToken>next</NextContinuationToken>")
            return Response((f'<ListBucketResult xmlns="{archive.NS[1:-1]}">'
                             f"{body}{tail}</ListBucketResult>").encode())
        date, key = parsed.path.removeprefix("/" + archive.PREFIX).split("/")
        self.requests.append((date, key))
        if self.fail == key:
            raise TimeoutError("offline")
        payload = PAYLOADS[key]
        return Response(payload[:-1] if self.short == key else payload)


class BulkTest(unittest.TestCase):
    def run_bulk(self, root, source, reset=RESET, **kwargs):
        return bulk.collect_bulk(root, reset, opener=source, attempts=1, **kwargs)

    def test_resume_after_failure_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as root:
            source = Source()
            source.fail = KEYS[1]
            first = self.run_bulk(root, source)
            self.assertEqual((first["downloaded"], first["failed"]), (1, 1))
            self.assertEqual(first["resets"][RESET]["listed"], 2)
            folder = Path(root) / archive.backup_path(RESET, KEYS[0])
            manifest = folder / (KEYS[0] + ".backref.json")
            original = manifest.read_bytes()
            source.fail = None
            source.requests.clear()
            second = self.run_bulk(root, source)
            self.assertEqual((second["downloaded"], second["reused"], second["failed"]), (1, 1, 0))
            self.assertEqual(source.requests, [(RESET, KEYS[1])])
            self.assertEqual(manifest.read_bytes(), original)
            source.requests.clear()
            third = self.run_bulk(root, source)
            self.assertEqual((third["downloaded"], third["reused"]), (0, 2))
            self.assertEqual(source.requests, [])

    def test_corrupt_existing_backup_is_not_skipped_or_overwritten(self):
        with tempfile.TemporaryDirectory() as root:
            source = Source()
            self.run_bulk(root, source)
            artifact = Path(root) / archive.backup_path(RESET, KEYS[0]) / KEYS[0]
            corrupt = b"x" * artifact.stat().st_size
            artifact.write_bytes(corrupt)
            source.requests.clear()
            report = self.run_bulk(root, source)
            self.assertEqual((report["failed"], report["reused"]), (1, 1))
            self.assertEqual(report["resets"][RESET]["errors"][0]["key"], KEYS[0])
            self.assertEqual(source.requests, [])
            self.assertEqual(artifact.read_bytes(), corrupt)

    def test_size_mismatch_never_publishes(self):
        with tempfile.TemporaryDirectory() as root:
            source = Source()
            source.short = KEYS[0]
            report = self.run_bulk(root, source)
            self.assertEqual((report["failed"], report["downloaded"]), (1, 1))
            self.assertFalse((Path(root) / archive.backup_path(RESET, KEYS[0])).exists())

    def test_all_resets_have_independent_checkpoints(self):
        with tempfile.TemporaryDirectory() as root:
            source = Source()
            self.run_bulk(root, source)
            source.requests.clear()
            report = self.run_bulk(root, source, reset=None)
            self.assertEqual((report["downloaded"], report["reused"]), (2, 2))
            self.assertEqual(source.requests, [(OTHER, key) for key in KEYS])

    def test_incomplete_backup_and_symlink_fail_closed(self):
        with tempfile.TemporaryDirectory() as root:
            source = Source()
            folder = Path(root) / archive.backup_path(RESET, KEYS[0])
            folder.mkdir(parents=True)
            report = self.run_bulk(root, source)
            self.assertEqual((report["failed"], report["downloaded"]), (1, 1))
            self.assertEqual(source.requests, [(RESET, KEYS[1])])
            folder.rmdir()
            folder.symlink_to(Path(root) / archive.backup_path(RESET, KEYS[1]),
                              target_is_directory=True)
            source.requests.clear()
            report = self.run_bulk(root, source)
            self.assertEqual((report["failed"], report["reused"]), (1, 1))
            self.assertEqual(source.requests, [])

    def test_interruption_leaves_completed_batches_for_restart(self):
        with tempfile.TemporaryDirectory() as root:
            source = Source()
            def interrupt(url):
                if url.endswith(KEYS[1]):
                    raise KeyboardInterrupt()
                return source(url)
            with self.assertRaises(KeyboardInterrupt):
                self.run_bulk(root, interrupt)
            source.requests.clear()
            report = self.run_bulk(root, source)
            self.assertEqual((report["downloaded"], report["reused"]), (1, 1))
            self.assertEqual(source.requests, [(RESET, KEYS[1])])

    def test_progress_reports_real_batch_outcomes_and_remaining_resets(self):
        with tempfile.TemporaryDirectory() as root:
            from import_progress import Progress, read_progress
            source = Source()
            source.fail = KEYS[1]
            path = Path(root) / "progress.json"
            progress = Progress(path)
            snapshots = []
            original = progress.publish

            def capture(phase, **kwargs):
                original(phase, **kwargs)
                snapshots.append(read_progress(path))

            with patch.object(progress, "publish", side_effect=capture):
                report = self.run_bulk(root, source, reset=None, progress=progress)
            self.assertEqual(snapshots[0]["phase"], "discovering")
            self.assertEqual(snapshots[1]["unlisted_resets"], 2)
            self.assertEqual(snapshots[2]["listed"], 2)
            self.assertEqual(snapshots[2]["unlisted_resets"], 1)
            last = snapshots[-1]
            self.assertEqual(last["phase"], "finished")
            self.assertEqual((last["listed"], last["downloaded"], last["failed"]), (4, 2, 2))
            self.assertEqual(last["failed"], report["failed"])
            source.fail = None
            self.run_bulk(root, source, reset=None, progress=Progress(path))
            last = read_progress(path)
            self.assertEqual((last["downloaded"], last["reused"], last["failed"]), (2, 2, 0))

    def test_cli_exit_status(self):
        for failed in (0, 1):
            with patch.object(bulk, "collect_bulk", return_value={"failed": failed}), patch("builtins.print"):
                self.assertEqual(bulk.main(["--reset", RESET, "--archive", "unused"]), failed)


if __name__ == "__main__":
    unittest.main()
