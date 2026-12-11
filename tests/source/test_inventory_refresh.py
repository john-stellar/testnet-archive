"""Offline regression coverage for scheduled complete source inventory snapshots."""

import configparser
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_inventory import EMPTY, OLDER, RESET, batch, listing

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "source_inventory_refresh", ROOT / "tools/refresh-source-inventory.py")
refresh = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(refresh)


class SourceInventoryRefreshTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.output = Path(folder.name) / "state" / "inventory.json"

    def scan(self, *pages):
        responses = iter(pages)
        result = refresh.refresh(self.output, limit=2, opener=lambda url: next(responses))
        self.assertIsNone(next(responses, None))
        return result

    def test_complete_paginated_refresh_and_replacement(self):
        result = self.scan(
            listing(resets=[RESET], token="next"),
            listing(resets=[EMPTY, OLDER]),
            listing(),
            listing(objects=[(OLDER, batch(2, 3), 10)]),
            listing(objects=[(RESET, batch(4, 5), 20)], token="more"),
            listing(objects=[(RESET, batch(8, 9), 30)]),
        )
        first = json.loads(self.output.read_text())
        self.assertEqual(result["reset_count"], 3)
        self.assertEqual(result["batch_count"], 3)
        self.assertEqual(first["resets"][RESET]["batch_count"], 2)
        self.assertEqual(first["resets"][EMPTY]["batches"], [])
        self.assertEqual(first["observed_at"], result["observed_at"])
        self.assertLessEqual(first["scan_started_at"], first["observed_at"])
        self.assertIn("not decoded or consensus-verified", first["scope"])
        self.assertTrue(first["discovery"]["initial_scan"])
        self.assertFalse(first["discovery"]["coverage_changes"]["baseline_available"])

        result = self.scan(listing(resets=[RESET]), listing(objects=[(RESET, batch(4, 5), 21)]))
        second = json.loads(self.output.read_text())
        self.assertFalse(second["discovery"]["initial_scan"])
        self.assertEqual(result["missing_batch_count"], 2)
        self.assertEqual(second["discovery"]["coverage_changes"]["removed_ledger_count"], 4)
        self.assertEqual(second["discovery"]["coverage_changes"]["missing_resets"],
                         [EMPTY, OLDER])
        self.assertEqual(set(second["resets"]), {RESET})
        self.assertGreaterEqual(second["observed_at"], first["observed_at"])
        self.assertEqual(second["resets"][RESET]["size_bytes"], 21)
        self.assertEqual(list(self.output.parent.glob("*.tmp")), [])

    def test_legacy_inventory_artifact_is_used_as_baseline(self):
        key = batch(2, 3)
        previous = self.output.with_name("previous.json")
        previous.parent.mkdir(parents=True, exist_ok=True)
        previous.write_text(json.dumps({
            "source": refresh.SOURCE,
            "resets": {RESET: {"batches": [
                {"key": key, "first": 2, "last": 3, "size_bytes": 10}
            ]}},
        }), encoding="utf-8")
        pages = iter([
            listing(resets=[RESET]),
            listing(objects=[(RESET, key, 11)]),
        ])
        result = refresh.refresh(
            self.output, previous=previous, limit=2,
            opener=lambda url: next(pages),
        )
        snapshot = json.loads(self.output.read_text())
        self.assertFalse(snapshot["discovery"]["initial_scan"])
        self.assertEqual(result["changed_batch_count"], 1)
        self.assertEqual(snapshot["discovery"]["coverage_changes"]["added_ledger_count"], 0)
        self.assertEqual(snapshot["discovery"]["changed_batches"][0]["changed_fields"],
                         ["size_bytes"])

    def test_failed_later_page_preserves_previous_success(self):
        self.scan(listing(resets=[RESET]), listing())
        before = self.output.read_bytes()
        with self.assertRaises(refresh.ET.ParseError):
            self.scan(listing(resets=[RESET]), listing(token="more"), io.BytesIO(b"not XML"))
        self.assertEqual(self.output.read_bytes(), before)

    def test_failed_publication_preserves_previous_success(self):
        self.scan(listing(resets=[RESET]), listing())
        before = self.output.read_bytes()
        with patch.object(refresh.os, "replace", side_effect=OSError("disk failure")):
            with self.assertRaises(OSError):
                self.scan(listing(resets=[OLDER]), listing())
        self.assertEqual(self.output.read_bytes(), before)
        self.assertEqual(list(self.output.parent.glob("*.tmp")), [])

    def test_reject_reset_filtered_refresh(self):
        with self.assertRaises(ValueError):
            refresh.refresh(self.output, reset=RESET)
        self.assertFalse(self.output.exists())

    def test_persistent_timer_and_ci_schedule(self):
        units = ROOT / "deploy/systemd"
        timer = configparser.ConfigParser(interpolation=None)
        timer.read(units / "testnet-archive-inventory.timer")
        self.assertEqual(timer["Timer"]["OnCalendar"], "*-*-* *:37:00 UTC")
        self.assertTrue(timer["Timer"].getboolean("Persistent"))
        self.assertEqual(timer["Timer"]["Unit"], "testnet-archive-inventory.service")
        service = configparser.ConfigParser(interpolation=None)
        service.read(units / timer["Timer"]["Unit"])
        self.assertEqual(service["Service"]["Type"], "oneshot")
        self.assertEqual(service["Service"]["StateDirectory"], "testnet-archive")
        self.assertIn("tools/refresh-source-inventory.py --output %S/testnet-archive/source-inventory.json",
                      service["Service"]["ExecStart"])
        workflow = (ROOT / ".github/workflows/source-inventory.yml").read_text()
        self.assertIn("cron: '37 4 * * *'", workflow)
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("if-no-files-found: error", workflow)
        self.assertIn("retention-days: 30", workflow)
        self.assertIn("actions: read", workflow)
        self.assertIn("issues: write", workflow)
        self.assertIn("listWorkflowRuns", workflow)
        self.assertIn("actions/download-artifact@v4", workflow)
        self.assertIn("coverage_changes", workflow)
        self.assertIn("Upstream historical coverage changed", workflow)


if __name__ == "__main__":
    unittest.main()
