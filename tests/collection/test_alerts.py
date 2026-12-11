"""Offline alert regression tests."""
import contextlib
import importlib.util
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
spec = importlib.util.spec_from_file_location(
    "collection_alerts", Path(sys.path[0]) / "collection/alerts.py")
alerts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(alerts)

RESET = "2026-08-14"
OLD = "2026-05-15"


class CollectionAlertsTest(unittest.TestCase):
    def assess(self, remote, local=None, **kwargs):
        return alerts.assess(
            archive="backups" if local is not None else None,
            inventory_loader=lambda reset: {"resets": remote},
            audit_loader=lambda root: local,
            **kwargs)["alerts"]

    def test_healthy_collection_and_unknown_tail(self):
        self.assertEqual(self.assess(
            {RESET: {"ranges": [[2, 10]]}},
            {"failed": 0, "resets": {RESET: {"ranges": [[2, 10]]}}}), [])

    def test_source_and_local_gaps_and_reset_isolation(self):
        actual = self.assess(
            {RESET: {"ranges": [[4, 6], [9, 12]]}},
            {"failed": 1, "resets": {RESET: {"ranges": [[4, 5], [10, 10]]},
                                     OLD: {"ranges": [[2, 12]]}}},
            collection_exit_code=7)
        self.assertEqual(actual, [
            {"kind": "collection-failed", "exit_code": 7},
            {"kind": "backup-verification-failed", "count": 1},
            {"kind": "source-coverage-gap", "reset_date": RESET, "ranges": [[2, 3], [7, 8]]},
            {"kind": "collection-coverage-gap", "reset_date": RESET,
             "ranges": [[6, 6], [9, 9], [11, 12]]},
            {"kind": "local-coverage-gap", "reset_date": RESET, "ranges": [[2, 3], [6, 9]]},
        ])

    def test_empty_archive_and_empty_source(self):
        self.assertEqual(self.assess(
            {RESET: {"ranges": [[2, 5]]}, OLD: {"ranges": []}},
            {"failed": 0, "resets": {}}), [
                {"kind": "empty-source-reset", "reset_date": OLD},
                {"kind": "collection-coverage-gap", "reset_date": RESET, "ranges": [[2, 5]]},
            ])
        self.assertEqual(self.assess({}), [{"kind": "no-source-resets"}])

    def test_source_outage_does_not_hide_local_failure(self):
        def unavailable(reset):
            raise OSError("private connection detail")
        report = alerts.assess(
            archive="backups", inventory_loader=unavailable,
            audit_loader=lambda root: {"failed": 1, "resets": {}},
            collection_exit_code=2)
        self.assertEqual([a["kind"] for a in report["alerts"]],
                         ["collection-failed", "backup-verification-failed", "inventory-failed"])
        self.assertNotIn("private connection detail", json.dumps(report))

    def test_audit_outage_does_not_hide_source_gap(self):
        def unavailable(root):
            raise ValueError("bad archive")
        report = alerts.assess(archive="backups", audit_loader=unavailable,
                               inventory_loader=lambda reset: {"resets": {RESET: {"ranges": [[3, 5]]}}})
        self.assertEqual([a["kind"] for a in report["alerts"]],
                         ["audit-failed", "source-coverage-gap"])

    def test_cli_exit_and_alert_delivery(self):
        for failed in (0, 1):
            report = {"failed": failed, "alerts": [{"kind": "collection-failed"}] if failed else []}
            out, err = io.StringIO(), io.StringIO()
            with patch.object(alerts, "assess", return_value=report), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertEqual(alerts.main(["--collection-exit-code", str(failed)]), failed)
            self.assertEqual(json.loads(out.getvalue()), report)
            self.assertEqual("ALERT:" in err.getvalue(), bool(failed))

    def test_cli_notifies_configured_administrator(self):
        report = {"failed": 1, "alerts": [{"kind": "source-coverage-gap"}]}
        with patch.object(alerts, "assess", return_value=report), \
                patch.object(alerts, "notify_admin") as notify, \
                patch.dict("os.environ", {"ARCHIVE_ADMIN_NOTIFICATION_EMAIL": "operator@example.org"}), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(alerts.main([]), 1)
        notify.assert_called_once_with("collection", report["alerts"],
                                       recipient="operator@example.org", state_path=None)


if __name__ == "__main__":
    unittest.main()
