"""Offline tests for namespace quota enforcement and billing alerts."""

import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS.parent))
from object_storage import LocalObjectStorage, ObjectInfo
from storage_quota import QuotaObjectStorage, StoragePolicy, StorageQuotaExceeded, assess, usage
from tools.storage import alerts as storage_alerts


class StorageQuotaTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.storage = LocalObjectStorage(self.root)

    def test_quota_exact_boundary_and_immutable_keys(self):
        store = QuotaObjectStorage(self.storage, 5)
        store.put("first", io.BytesIO(b"abc"))
        with self.assertRaises(StorageQuotaExceeded):
            store.put("too-big", io.BytesIO(b"xyz"))
        self.assertEqual(usage(store), (3, 1))
        source = io.BytesIO(b"skipxy")
        source.seek(4)
        self.assertEqual(store.put("second", source), ObjectInfo("second", 2))
        self.assertFalse(source.closed)
        with self.assertRaises(FileExistsError):
            store.put("first", io.BytesIO(b""))
        with self.assertRaises(StorageQuotaExceeded):
            store.put("third", io.BytesIO(b"z"))
        self.assertEqual(usage(store), (5, 2))

    def test_same_instance_serializes_concurrent_writes(self):
        store = QuotaObjectStorage(self.storage, 5)

        def write(key):
            try:
                store.put(key, io.BytesIO(b"abcd"))
                return True
            except StorageQuotaExceeded:
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(write, ["a", "b"]))
        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(usage(store), (4, 1))

    def test_listing_errors_and_duplicate_keys_fail_closed(self):
        store = QuotaObjectStorage(self.storage, 5)
        with patch.object(self.storage, "list", side_effect=OSError("unavailable")):
            with self.assertRaises(OSError):
                store.put("a", io.BytesIO(b"x"))
        entry = ObjectInfo("a", 1)
        with patch.object(self.storage, "list", return_value=iter([entry, entry])):
            with self.assertRaises(ValueError):
                usage(self.storage)
        self.assertEqual(usage(self.storage), (0, 0))

    def test_cost_thresholds_use_exact_values(self):
        self.storage.put("a", io.BytesIO(b"12345678"))
        policy = StoragePolicy(10, "1.00", "100000000")
        report = assess(self.storage, policy, month_to_date_usd="1.00")
        self.assertEqual(report["monthly_storage_estimate_usd"], "0.80")
        self.assertEqual(report["remaining_bytes"], 2)
        self.assertEqual(report["alerts"], [
            {"kind": "storage-quota", "severity": "warning"},
            {"kind": "estimated-monthly-storage-cost", "severity": "warning"},
            {"kind": "reported-month-to-date-cost", "severity": "critical"},
        ])
        self.storage.put("b", io.BytesIO(b"90"))
        report = assess(self.storage, policy)
        self.assertIsNone(report["reported_month_to_date_usd"])
        self.assertEqual([a["severity"] for a in report["alerts"]], ["critical", "critical"])

    def test_invalid_policies(self):
        for args in [(-1, "1", "1"), (True, "1", "1"), (1, "NaN", "1"),
                     (1, "1.001", "1"), (1, "1", "-1"), (1, "1", "1", 0)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                StoragePolicy(*args)

    def test_cli_exit_and_json(self):
        cmd = [sys.executable, str(TOOLS / "storage/alerts.py"),
               "--local-root", str(self.root), "--max-bytes", "10",
               "--monthly-budget-usd", "1", "--monthly-usd-per-gb", "0.01"]
        result = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["retained_bytes"], 0)
        self.storage.put("a", io.BytesIO(b"12345678"))
        result = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("storage-quota", result.stderr)
        result = subprocess.run(cmd + ["--month-to-date-usd", "invalid"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("assessment failed", result.stderr)

    def test_cli_notifies_configured_administrator(self):
        self.storage.put("a", io.BytesIO(b"12345678"))
        args = ["--local-root", str(self.root), "--max-bytes", "10",
                "--monthly-budget-usd", "1", "--monthly-usd-per-gb", "0.01"]
        with patch.object(storage_alerts, "notify_admin") as notify, \
                patch.dict("os.environ", {"ARCHIVE_ADMIN_NOTIFICATION_EMAIL": "operator@example.org"}), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(storage_alerts.main(args), 1)
        notify.assert_called_once()
        self.assertEqual(notify.call_args.args[0], "storage")
        self.assertEqual(notify.call_args.kwargs["recipient"], "operator@example.org")


if __name__ == "__main__":
    unittest.main()
