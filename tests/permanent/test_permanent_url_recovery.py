"""Cross-layer permalink regression from pinned XDR through rebuilt search indexes."""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

from tests.test_rebuild_search import RebuildSearchTest, KEY, RESETS, TX, recovery

TOOLS = Path(__file__).resolve().parents[2] / "tools"


class PermanentUrlRecoveryTest(unittest.TestCase):
    # Reuse fixture construction without inheriting its unrelated test cases.
    setUp = RebuildSearchTest.setUp
    backup = RebuildSearchTest.backup
    paths = RebuildSearchTest.paths
    pin = RebuildSearchTest.pin
    def test_permalinks_survive_storage_migration_and_index_reconstruction(self):
        # Capture published identities before changing either backing layer.
        expected = {"reset": RESETS[0], "other_reset": RESETS[1],
                    "ledger": 3, "hash": TX.hex(), "key": KEY}
        initial = self.root / "initial-indexes"
        with patch.object(recovery.archive, "request",
                          side_effect=AssertionError("unexpected network access")):
            first = recovery.rebuild(self.source, initial, self.catalog, self.digest)

        # Migrate independently pinned bytes to another storage root. The old
        # root disappears so the reconstruction cannot accidentally use it.
        spec = importlib.util.spec_from_file_location(
            "replicate", TOOLS / "replicate-archive.py")
        replica = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(replica)
        migrated = self.root / "migrated-provider"
        report = replica.replicate(self.source, migrated, self.catalog, self.digest)
        self.assertEqual(report["failed"], 0)
        shutil.rmtree(self.source)

        # Reconstruct indexes into a fresh database-export directory entirely
        # from the migrated retained archive, without remote dependencies.
        rebuilt = self.root / "reconstructed-indexes"
        with patch.object(recovery.archive, "request",
                          side_effect=AssertionError("unexpected network access")):
            second = recovery.rebuild(migrated, rebuilt, self.catalog, self.digest)
        self.assertEqual(first, second)

        def indexes(root, manifest):
            return [json.loads((root / row["index"]).read_text(encoding="utf-8"))
                    for row in manifest["indexes"]]

        before, after = indexes(initial, first), indexes(rebuilt, second)
        self.assertEqual(before, after)
        fixture = self.root / "permalink-recovery.json"
        fixture.write_text(json.dumps({"reference": expected, "before": before,
                                       "after": after}), encoding="utf-8")
        result = subprocess.run(
            ["node", "--test", str(Path(__file__).with_name(
                "permanent-url-recovery.test.mjs"))],
            env={**os.environ, "PERMANENT_URL_RECOVERY_FIXTURE": str(fixture)},
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
