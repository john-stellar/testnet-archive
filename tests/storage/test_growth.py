"""Offline tests for persistent object-storage growth monitoring."""

import configparser
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from tools.storage.growth import observe_growth

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"


class StorageGrowthTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.objects = self.root / "objects"
        self.objects.mkdir()
        self.state = self.root / "storage-growth.json"

    def observe(self, now, retained, quota=100, **options):
        return observe_growth(self.state, retained, quota,
                              clock=lambda: now, **options)

    def test_first_sample_does_not_invent_growth(self):
        report = self.observe(1000, 80)
        self.assertFalse(report["history_ready"])
        self.assertIsNone(report["growth_bytes"])
        self.assertIsNone(report["projected_days_to_quota"])
        self.assertEqual(report["alerts"], [])
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o600)

    def test_growth_window_requires_a_full_baseline(self):
        self.observe(1000, 80)
        short = self.observe(1000 + 23 * 3600, 85)
        self.assertFalse(short["history_ready"])
        ready = self.observe(1000 + 24 * 3600, 90)
        self.assertTrue(ready["history_ready"])
        self.assertEqual(ready["baseline_retained_bytes"], 80)
        self.assertEqual(ready["growth_bytes"], 10)

    def test_growth_forecast_warns_and_escalates_before_quota(self):
        self.observe(1000, 80)
        critical = self.observe(1000 + 86400, 90)
        self.assertEqual(critical["growth_bytes_per_day"], 10.0)
        self.assertEqual(critical["projected_days_to_quota"], 1.0)
        self.assertEqual(critical["alerts"][0]["severity"], "critical")

        self.state.unlink()
        self.observe(1000, 50)
        warning = self.observe(1000 + 86400, 55)
        self.assertEqual(warning["projected_days_to_quota"], 9.0)
        self.assertEqual(warning["alerts"][0]["severity"], "warning")

    def test_zero_baseline_has_defined_byte_rate_and_no_division_error(self):
        self.observe(1000, 0)
        report = self.observe(1000 + 86400, 10)
        self.assertIsNone(report["growth_percent"])
        self.assertEqual(report["growth_bytes_per_day"], 10.0)
        self.assertEqual(report["projected_days_to_quota"], 9.0)

    def test_flat_or_declining_storage_does_not_forecast_exhaustion(self):
        self.observe(1000, 90)
        report = self.observe(1000 + 86400, 80)
        self.assertEqual(report["growth_bytes"], -10)
        self.assertLess(report["growth_bytes_per_day"], 0)
        self.assertIsNone(report["projected_days_to_quota"])
        self.assertEqual(report["alerts"], [])

    def test_history_is_bounded_to_hourly_samples_and_contains_no_object_keys(self):
        self.observe(1000, 10)
        self.observe(2000, 20)
        state = json.loads(self.state.read_text())
        self.assertEqual(len(state["samples"]), 1)
        self.assertEqual(state["samples"][0]["retained_bytes"], 10)
        self.assertNotIn("object_key", self.state.read_text())
        self.observe(4600, 30)
        samples = json.loads(self.state.read_text())["samples"]
        self.assertEqual(len(samples), 2)
        self.assertEqual(samples[-1]["retained_bytes"], 30)

    def test_corrupt_state_and_clock_regression_fail_closed(self):
        self.state.write_text("not-json")
        with self.assertRaises(ValueError):
            self.observe(1000, 10)
        self.state.unlink()
        self.observe(1000, 10)
        with self.assertRaises(ValueError):
            self.observe(999, 20)

    def test_non_hourly_state_samples_fail_closed(self):
        self.state.write_text(json.dumps({
            "version": 1,
            "samples": [
                {"observed_at": 1000, "retained_bytes": 10},
                {"observed_at": 1001, "retained_bytes": 20},
            ],
        }))
        with self.assertRaises(ValueError):
            self.observe(5000, 30)

    def test_invalid_configuration_is_rejected(self):
        for options in ({"window_hours": 0}, {"window_hours": 2161},
                        {"warning_days": 0}, {"critical_days": 31, "warning_days": 30}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.observe(1000, 10, **options)

    def test_concurrent_monitor_is_rejected(self):
        lock_path = self.state.with_name(self.state.name + ".lock")
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                self.observe(1000, 10)
        finally:
            os.close(fd)

    def test_alert_cli_reports_growth_forecast_from_persisted_history(self):
        import io
        from tools.object.storage import LocalObjectStorage

        LocalObjectStorage(self.objects).put("archive/object", io.BytesIO(b"x" * 90))
        self.state.write_text(json.dumps({
            "version": 1,
            "samples": [{"observed_at": time.time() - 2 * 86400, "retained_bytes": 80}],
        }))
        command = [sys.executable, str(TOOLS / "storage/alerts.py"),
                   "--local-root", str(self.objects), "--max-bytes", "100",
                   "--monthly-budget-usd", "100", "--monthly-usd-per-gb", "0.01",
                   "--state", str(self.state)]
        environment = {key: value for key, value in os.environ.items()
                      if not key.startswith("TESTNET_ARCHIVE_STORAGE_ALERTS_")}
        result = subprocess.run(command, capture_output=True, text=True, env=environment)
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["growth"]["growth_bytes"], 10)
        self.assertEqual(report["growth"]["projected_days_to_quota"], 2.0)
        self.assertIn("projected-storage-quota", result.stderr)
        self.assertNotIn("archive/object", self.state.read_text())

        unsafe_state = self.objects / "growth.json"
        unsafe_command = command[:-1] + [str(unsafe_state)]
        unsafe = subprocess.run(unsafe_command, capture_output=True, text=True, env=environment)
        self.assertEqual(unsafe.returncode, 2)
        self.assertFalse(unsafe_state.exists())

    def test_service_and_timer_schedule_growth_monitoring(self):
        service = configparser.ConfigParser(interpolation=None)
        service.read(ROOT / "deploy/systemd/testnet-archive-storage-alerts.service")
        self.assertEqual(service["Service"]["StateDirectory"], "testnet-archive")
        self.assertEqual(service["Service"]["UMask"], "0077")
        self.assertIn("storage-alerts.conf", service["Service"]["EnvironmentFile"])
        self.assertIn("--state %S/testnet-archive/storage-growth.json",
                      service["Service"]["ExecStart"])
        timer = configparser.ConfigParser(interpolation=None)
        timer.read(ROOT / "deploy/systemd/testnet-archive-storage-alerts.timer")
        self.assertEqual(timer["Timer"]["OnCalendar"], "hourly")
        self.assertTrue(timer["Timer"].getboolean("Persistent"))


if __name__ == "__main__":
    unittest.main()
