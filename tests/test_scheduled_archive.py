import argparse
import configparser
import importlib.util
import io
from pathlib import Path
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
SPEC = importlib.util.spec_from_file_location("scheduled_archive", ROOT / "tools/scheduled-archive.py")
scheduled = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(scheduled)


class ScheduledArchiveTests(unittest.TestCase):
    def test_bounded_collection_resumes_by_reset_and_key(self):
        key = "fffffffd--2.xdr.zst"
        dates = ["2025-01-01", "2025-02-01"]
        inventory = {"resets": {date: {"batches": [{"key": key, "first": 2}]}
                                for date in reversed(dates)}}

        def collect(date, relative, root, *args, **kwargs):
            folder = root / scheduled.archive.backup_path(date, relative)
            folder.mkdir(parents=True)
            (folder / (key + ".backref.json")).touch()
            return {"reset": date}

        with tempfile.TemporaryDirectory() as temp, \
                patch.object(scheduled.archive, "inventory", return_value=inventory), \
                patch.object(scheduled.archive, "collect", side_effect=collect) as capture:
            root = Path(temp)
            first = scheduled.collect_missing(root, 1, 100, 100, authorized_resets=dates)
            second = scheduled.collect_missing(root, 1, 100, 100, authorized_resets=dates)
            third = scheduled.collect_missing(root, 1, 100, 100, authorized_resets=dates)
            self.assertEqual(first, {"collected": [{"reset": dates[0]}], "existing": 0, "deferred": 1, "awaiting_authorization": []})
            self.assertEqual(second, {"collected": [{"reset": dates[1]}], "existing": 1, "deferred": 0, "awaiting_authorization": []})
            self.assertEqual(third, {"collected": [], "existing": 2, "deferred": 0, "awaiting_authorization": []})
            self.assertEqual(capture.call_count, 2)

    def test_scheduled_collection_requires_exact_authorization(self):
        key = "fffffffd--2.xdr.zst"
        dates = ["2025-01-01", "2025-02-01"]
        inventory = {"resets": {date: {"batches": [{"key": key, "first": 2}]}
                                for date in dates}}
        with tempfile.TemporaryDirectory() as temp, \
                patch.object(scheduled.archive, "inventory", return_value=inventory), \
                patch.object(scheduled.archive, "collect", return_value={}) as capture:
            root = Path(temp)
            report = scheduled.collect_missing(root, 100, 100, 100)
            self.assertEqual(report["awaiting_authorization"], dates)
            capture.assert_not_called()
            report = scheduled.collect_missing(root, 100, 100, 100, authorized_resets=[dates[0]])
            self.assertEqual(report["awaiting_authorization"], [dates[1]])
            self.assertEqual(capture.call_count, 1)
            self.assertEqual(capture.call_args.args[0], dates[0])
            with self.assertRaises(ValueError):
                scheduled.collect_missing(root, 100, 100, 100, authorized_resets=["all"])
            self.assertEqual(capture.call_count, 1)

    def test_selected_resets_collect_late_batches_without_replacing_history(self):
        dates = ["2025-01-01", "2025-02-01", "2025-03-01"]
        key = "fffffffd--2.xdr.zst"
        late = "fffffffb--4.xdr.zst"
        batches = {date: [{"key": key, "first": 2}] for date in dates}

        def inventory(*, reset):
            return {"resets": {reset: {"batches": batches[reset]}}}

        def collect(date, relative, root, *args, **kwargs):
            folder = root / scheduled.archive.backup_path(date, relative)
            folder.mkdir(parents=True)
            (folder / (relative + ".backref.json")).write_text("retained")
            return {"reset": date, "key": relative}

        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()), \
                patch.object(scheduled.archive, "inventory", side_effect=inventory) as listing, \
                patch.object(scheduled.archive, "collect", side_effect=collect) as capture:
            root = Path(temp)
            args = argparse.Namespace(mode="collect", archive=root, max_batches=100,
                                      max_bytes=100, max_decoded_bytes=100,
                                      resets=[dates[2], dates[0], dates[0]],
                                      authorize_reset=dates)
            self.assertEqual(scheduled.run(args), 0)
            previous = root / scheduled.archive.backup_path(dates[0], key)
            manifest = previous / (key + ".backref.json")
            before = manifest.read_bytes()
            batches[dates[0]].append({"key": late, "first": 4})
            batches[dates[1]].append({"key": late, "first": 4})
            self.assertEqual(scheduled.run(args), 0)
            self.assertEqual(manifest.read_bytes(), before)
            self.assertEqual([(call.args[0], call.args[1]) for call in capture.call_args_list],
                             [(dates[0], key), (dates[2], key), (dates[0], late)])
            self.assertEqual([call.kwargs["reset"] for call in listing.call_args_list],
                             [dates[0], dates[2], dates[0], dates[2]])
            self.assertFalse((root / dates[1]).exists())
            self.assertEqual(scheduled.run(args), 0)
            self.assertEqual(capture.call_count, 3)

    def test_invalid_explicit_selection_fails_before_listing(self):
        with tempfile.TemporaryDirectory() as temp, \
                patch.object(scheduled.archive, "inventory") as listing:
            for selection in ([], ["2025-01-01", "invalid"]):
                with self.subTest(selection=selection), self.assertRaises(ValueError):
                    scheduled.collect_missing(Path(temp), 1, 100, 100, resets=selection)
            listing.assert_not_called()

    def test_cli_accepts_repeated_reset_dates_only_for_collection(self):
        with patch.object(scheduled, "run", return_value=0) as run, \
                patch.object(sys, "argv", ["scheduled-archive.py", "collect",
                    "--archive", "/unused", "--reset", "2025-01-01",
                    "--reset", "2025-02-01", "--authorize-reset", "2025-01-01"]):
            self.assertEqual(scheduled.main(), 0)
            self.assertEqual(run.call_args.args[0].resets, ["2025-01-01", "2025-02-01"])
            self.assertEqual(run.call_args.args[0].authorize_reset, ["2025-01-01"])
        with patch.object(scheduled, "run") as run, \
                patch.object(sys, "argv", ["scheduled-archive.py", "audit",
                    "--archive", "/unused", "--reset", "2025-01-01"]):
            with self.assertRaises(SystemExit) as failure:
                scheduled.main()
            self.assertEqual(failure.exception.code, 2)
            run.assert_not_called()

    def test_selection_does_not_authorize_collection(self):
        dates = ["2025-01-01", "2025-02-01"]
        key = "fffffffd--2.xdr.zst"

        def inventory(*, reset):
            return {"resets": {reset: {"batches": [{"key": key, "first": 2}]}}}

        with tempfile.TemporaryDirectory() as temp, \
                patch.object(scheduled.archive, "inventory", side_effect=inventory) as listing, \
                patch.object(scheduled.archive, "collect", return_value={}) as capture:
            root = Path(temp)
            report = scheduled.collect_missing(root, 100, 100, 100,
                                               resets=[dates[0]])
            self.assertEqual(report["awaiting_authorization"], [dates[0]])
            capture.assert_not_called()
            report = scheduled.collect_missing(root, 100, 100, 100,
                                               resets=[dates[0]], authorized_resets=[dates[1]])
            self.assertEqual(report["awaiting_authorization"], [dates[0]])
            capture.assert_not_called()
            report = scheduled.collect_missing(root, 100, 100, 100,
                                               resets=[dates[0]], authorized_resets=dates)
            self.assertEqual(report["awaiting_authorization"], [])
            capture.assert_called_once()
            self.assertEqual(capture.call_args.args[0], dates[0])
            self.assertEqual([call.kwargs["reset"] for call in listing.call_args_list],
                             [dates[0]] * 3)

    def test_cli_rejects_authorization_for_audit(self):
        with patch.object(scheduled, "run") as run, \
                patch.object(sys, "argv", ["scheduled-archive.py", "audit",
                    "--archive", "/unused", "--authorize-reset", "2025-01-01"]):
            with self.assertRaises(SystemExit) as failure:
                scheduled.main()
            self.assertEqual(failure.exception.code, 2)
            run.assert_not_called()

    def test_bad_existing_path_is_not_silently_skipped(self):
        key = "fffffffd--2.xdr.zst"
        date = "2025-01-01"
        inventory = {"resets": {date: {"batches": [{"key": key, "first": 2}]}}}
        with tempfile.TemporaryDirectory() as temp, \
                patch.object(scheduled.archive, "inventory", return_value=inventory), \
                patch.object(scheduled.archive, "collect") as capture:
            root = Path(temp)
            (root / scheduled.archive.backup_path(date, key)).mkdir(parents=True)
            with self.assertRaises(ValueError):
                scheduled.collect_missing(root, 1, 100, 100, authorized_resets=[date])
            capture.assert_not_called()

    def test_collection_errors_propagate(self):
        with tempfile.TemporaryDirectory() as temp, \
                patch.object(scheduled.archive, "inventory", side_effect=OSError("unavailable")):
            args = argparse.Namespace(mode="collect", archive=Path(temp), max_batches=1,
                                      max_bytes=100, max_decoded_bytes=100, authorize_reset=[])
            with self.assertRaises(OSError):
                scheduled.run(args)

    def test_audit_requires_nonempty_passing_results(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            args = argparse.Namespace(mode="audit", archive=Path(temp), max_decoded_bytes=100)
            for report, expected in [
                ({"failed": 1, "results": [{}]}, 1),
                ({"failed": 0, "results": []}, 1),
                ({"failed": 0, "results": [{}]}, 0),
            ]:
                with patch.object(scheduled.archive, "audit", return_value=report) as audit:
                    self.assertEqual(scheduled.run(args), expected)
                    audit.assert_called_once_with(Path(temp), verify_hash_chain=True,
                                                  max_decoded_bytes=100)

    def test_timer_configuration(self):
        units = ROOT / "deploy/systemd"
        for mode, calendar in [("collect", "*-*-* *:15:00 UTC"),
                               ("audit", "*-*-* 03:45:00 UTC")]:
            config = configparser.ConfigParser(interpolation=None)
            config.read(units / f"testnet-archive-{mode}.timer")
            self.assertEqual(config["Timer"]["OnCalendar"], calendar)
            self.assertTrue(config["Timer"].getboolean("Persistent"))
            self.assertEqual(config["Timer"]["Unit"], f"testnet-archive@{mode}.service")
        config = configparser.ConfigParser(interpolation=None)
        config.read(units / "testnet-archive@.service")
        self.assertIn("scheduled-archive.py %i --archive %S/testnet-archive/backups",
                      config["Service"]["ExecStart"])
        self.assertEqual(config["Service"]["StateDirectory"], "testnet-archive")


if __name__ == "__main__":
    unittest.main()
