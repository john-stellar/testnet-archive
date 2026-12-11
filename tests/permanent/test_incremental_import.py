"""Exercise permanent references across additive retained-archive publication."""

import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import unittest
from unittest.mock import patch

import zstandard

from tests.test_rebuild_search import RebuildSearchTest, KEY, RESETS, TX, recovery
from tests.verify.test_ledger_records import record


class IncrementalImportUrlTest(unittest.TestCase):
    setUp = RebuildSearchTest.setUp
    backup = RebuildSearchTest.backup
    paths = RebuildSearchTest.paths
    pin = RebuildSearchTest.pin
    snapshot = RebuildSearchTest.snapshot

    def test_additional_batches_preserve_published_references(self):
        reset, other = RESETS
        # Begin with only the first reset and independently pinned source batch.
        shutil.rmtree(self.source / other)
        self.entries = [entry for entry in self.entries if entry["reset_date"] == reset]
        initial_digest = self.pin()
        initial = self.root / "published"
        expanded = self.root / "expanded"
        original_bytes = self.snapshot()

        with patch.object(recovery.archive, "request",
                          side_effect=AssertionError("unexpected network access")):
            before = recovery.rebuild(self.source, initial, self.catalog, initial_digest)

            # Append another batch in the original reset and the same ledger/hash
            # in a different reset, without rewriting the earlier pinned bytes.
            key = "FFFFFFFF--0-15/FFFFFFFB--4-5.xdr.zst"
            artifact, manifest = (self.source / path for path in
                                  recovery.pins.backup_paths(reset, key))
            artifact.parent.mkdir(parents=True)
            raw = struct.pack(">III", 4, 5, 2) + record(4) + record(5)
            artifact.write_bytes(zstandard.ZstdCompressor().compress(raw))
            object_name, first, last = recovery.archive.object_key(reset, key)
            metadata = recovery.backref.make_manifest(
                artifact, reset, "s3://aws-public-blockchain/" + object_name, first, last)
            manifest.write_text(json.dumps(metadata), encoding="utf-8")
            self.entries.append({
                "reset_date": reset, "key": key,
                "artifact_sha256": recovery.backref.file_digest(artifact),
                "manifest_sha256": recovery.backref.file_digest(manifest),
            })
            self.backup(other)
            # The existing fixture helper retains entries for other resets.
            after = recovery.rebuild(self.source, expanded, self.catalog, self.pin())

        self.assertEqual(before["batch_count"], 1)
        self.assertEqual(after["batch_count"], 3)
        self.assertEqual(after["ledger_occurrences"], 6)
        for relative, content in original_bytes.items():
            self.assertEqual((self.source / relative).read_bytes(), content)
        original = before["indexes"][0]
        self.assertIn(original, after["indexes"])
        self.assertEqual((initial / original["index"]).read_bytes(),
                         (expanded / original["index"]).read_bytes())

        def indexes(root, report):
            return [json.loads((root / row["index"]).read_text(encoding="utf-8"))
                    for row in report["indexes"]]

        fixture = self.root / "incremental-permalinks.json"
        fixture.write_text(json.dumps({
            "reset": reset, "other": other, "hash": TX.hex(), "key": KEY,
            "new_key": key, "before": indexes(initial, before),
            "after": indexes(expanded, after),
        }), encoding="utf-8")
        result = subprocess.run(
            ["node", "--test", str(Path(__file__).with_name("incremental-import.test.mjs"))],
            env={**os.environ, "INCREMENTAL_IMPORT_URL_FIXTURE": str(fixture)},
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
