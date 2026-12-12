"""Publication snapshot comparison, including real retained XDR reconstruction."""

import copy
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests import test_rebuild_search as fixtures

TOOL = Path(__file__).resolve().parents[2] / "tools" / "verify" / "published-ledgers.py"
spec = importlib.util.spec_from_file_location("published_ledgers", TOOL)
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)


class PublishedLedgerTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.published = Path(temp.name) / "published"
        self.rebuilt = Path(temp.name) / "rebuilt"
        self.published.mkdir()
        self.rebuilt.mkdir()
        self.index = {
            "schema": verifier.SCHEMA, "reset_date": "2026-05-01",
            "ledgers": [
                {"sequence": 2, "ledger_hash": "12" * 32,
                 "previous_ledger_hash": "34" * 32,
                 "transaction_hashes": ["56" * 32, "78" * 32],
                 "tx_set_hash": "9a" * 32, "tx_set_result_hash": "bc" * 32},
                {"sequence": 3, "ledger_hash": "de" * 32,
                 "previous_ledger_hash": "12" * 32, "transaction_hashes": []},
            ],
        }
        self.write(self.published, self.index)
        self.write(self.rebuilt, self.index)

    def write(self, root, index, name="batch.search.json"):
        (root / name).write_text(json.dumps(index), encoding="utf-8")

    def test_equal_and_legacy_optional_commitments(self):
        updated = copy.deepcopy(self.index)
        updated["ledgers"][1]["tx_set_hash"] = "ef" * 32
        self.write(self.rebuilt, updated)
        self.assertEqual(verifier.verify(self.published, self.rebuilt)["ledger_count"], 2)
        self.write(self.rebuilt, updated, "overlap.search.json")
        self.assertEqual(verifier.verify(self.published, self.rebuilt)["ledger_count"], 2)
        result = subprocess.run([sys.executable, str(TOOL), str(self.published),
                                 str(self.rebuilt)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["reset_count"], 1)

    def test_changed_and_missing_hashes(self):
        for field in ("ledger_hash", "previous_ledger_hash", "tx_set_hash",
                      "tx_set_result_hash", "transaction_hashes"):
            for missing in (True, False):
                with self.subTest(field=field, missing=missing):
                    candidate = copy.deepcopy(self.index)
                    row = candidate["ledgers"][0]
                    if missing:
                        del row[field]
                    elif field == "transaction_hashes":
                        row[field].reverse()
                    else:
                        row[field] = "ff" * 32
                    self.write(self.rebuilt, candidate)
                    with self.assertRaisesRegex(ValueError, field):
                        verifier.verify(self.published, self.rebuilt)

    def test_coverage_reset_conflicts_and_empty(self):
        candidate = copy.deepcopy(self.index)
        candidate["ledgers"].pop()
        self.write(self.rebuilt, candidate)
        with self.assertRaisesRegex(ValueError, "missing reconstructed ledger"):
            verifier.verify(self.published, self.rebuilt)
        candidate = copy.deepcopy(self.index)
        candidate["reset_date"] = "2026-08-14"
        self.write(self.rebuilt, candidate)
        with self.assertRaisesRegex(ValueError, "missing reconstructed ledger"):
            verifier.verify(self.published, self.rebuilt)
        self.write(self.rebuilt, self.index)
        self.write(self.rebuilt, candidate, "extra.search.json")
        with self.assertRaisesRegex(ValueError, "unexpected reconstructed ledger"):
            verifier.verify(self.published, self.rebuilt)
        candidate["reset_date"] = self.index["reset_date"]
        candidate["ledgers"][0]["ledger_hash"] = "ff" * 32
        self.write(self.rebuilt, candidate, "extra.search.json")
        with self.assertRaisesRegex(ValueError, "conflicting observations"):
            verifier.verify(self.published, self.rebuilt)
        for path in self.rebuilt.iterdir():
            path.unlink()
        with self.assertRaisesRegex(ValueError, "no ledger records"):
            verifier.verify(self.published, self.rebuilt)
        with self.assertRaisesRegex(ValueError, "separate directories"):
            verifier.verify(self.published, self.published)
        result = subprocess.run([sys.executable, str(TOOL), str(self.published),
                                 str(self.rebuilt)], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")


class ReconstructedPublicationTest(unittest.TestCase):
    setUp = fixtures.RebuildSearchTest.setUp
    backup = fixtures.RebuildSearchTest.backup
    paths = fixtures.RebuildSearchTest.paths
    pin = fixtures.RebuildSearchTest.pin

    def test_compare_retained_publication_after_rebuilding_from_original_xdr(self):
        published = self.root / "published"
        recovery = fixtures.recovery
        recovery.rebuild(self.source, published, self.catalog, self.digest)
        # Keep the prior publication independently, but remove the working index.
        working = self.root / "working"
        shutil.copytree(published, working)
        shutil.rmtree(working)
        recovery.rebuild(self.source, working, self.catalog, self.digest)
        report = verifier.verify(published, working)
        self.assertEqual(report["ledger_count"], 4)
        self.assertEqual(report["reset_count"], 2)
        index_path = next((working / fixtures.RESETS[0]).rglob("*.search.json"))
        index = json.loads(index_path.read_text(encoding="utf-8"))
        index["ledgers"][0]["ledger_hash"] = "ff" * 32
        index_path.write_text(json.dumps(index), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "ledger_hash"):
            verifier.verify(published, working)
