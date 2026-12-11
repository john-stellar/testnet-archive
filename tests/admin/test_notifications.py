"""Offline tests for shared administrator alert delivery and deduplication."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools.admin import notifications


class AdministratorNotificationsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.state = self.root / "state" / "notifications.json"
        self.send = Mock()

    def notify(self, alerts, recipient="operator@example.org", identity_fields=None):
        return notifications.notify_admin(
            "public-service", alerts, recipient=recipient,
            state_path=self.state, identity_fields=identity_fields, send=self.send,
        )

    def test_active_alerts_are_sent_once_and_rearm_after_clear(self):
        alert = {"kind": "endpoint-unavailable", "endpoint": "catalog"}
        self.assertEqual(self.notify([alert]), 1)
        self.assertEqual(self.notify([alert]), 0)
        self.send.assert_called_once_with(
            "operator@example.org", "public-service", [alert])
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.notify([]), 0)
        self.assertEqual(self.notify([alert]), 1)
        self.assertEqual(self.send.call_count, 2)

    def test_volatile_measurements_can_use_stable_identity_fields(self):
        first = {"kind": "public-endpoint-slow", "endpoint": "catalog",
                 "response_seconds": 3.1}
        second = {"kind": "public-endpoint-slow", "endpoint": "catalog",
                  "response_seconds": 4.8}
        fields = ("kind", "endpoint")
        self.assertEqual(self.notify([first], identity_fields=fields), 1)
        self.assertEqual(self.notify([second], identity_fields=fields), 0)
        self.send.assert_called_once_with("operator@example.org", "public-service", [first])

    def test_identity_fields_must_exist(self):
        with self.assertRaises(KeyError):
            self.notify([{"kind": "endpoint-slow"}], identity_fields=("kind", "endpoint"))
        with self.assertRaises(ValueError):
            self.notify([{"kind": "endpoint-slow"}], identity_fields="kind")

    def test_changed_recipient_rearms_active_alerts(self):
        alert = {"kind": "endpoint-slow", "endpoint": "catalog"}
        self.assertEqual(self.notify([alert]), 1)
        self.assertEqual(self.notify([alert], "backup@example.org"), 1)
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(self.send.call_args.args[0], "backup@example.org")

    def test_failed_delivery_is_retried_without_advancing_state(self):
        self.send.side_effect = subprocess.TimeoutExpired("sendmail", 30)
        alert = {"kind": "endpoint-unavailable"}
        with self.assertRaises(subprocess.TimeoutExpired):
            self.notify([alert])
        self.assertFalse(self.state.exists())
        self.send.side_effect = None
        self.assertEqual(self.notify([alert]), 1)
        self.assertEqual(self.send.call_count, 2)

    def test_environment_recipient_and_explicit_override(self):
        values = {notifications.RECIPIENT_ENV: "default@example.org"}
        self.assertEqual(notifications.resolve_recipient(environ=values), "default@example.org")
        self.assertEqual(notifications.resolve_recipient(
            "override@example.org", environ=values), "override@example.org")
        self.assertIsNone(notifications.resolve_recipient(environ={}))
        self.assertIsNone(notifications.resolve_recipient("", environ=values))
        for invalid in ("a@example.org\nBcc: b@example.org", "two@example.org,three@example.org",
                        "not-an-address"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                notifications.resolve_recipient(invalid)

    def test_sendmail_uses_fixed_command_and_json_alerts(self):
        alert = {"kind": "backup-verification-failed", "count": 2}
        with patch.object(notifications.subprocess, "run") as run:
            self.assertTrue(notifications.send_notification_email(
                "operator@example.org", "collection", [alert]))
        self.assertEqual(run.call_args.args[0], ["/usr/sbin/sendmail", "-oi", "-t"])
        message = run.call_args.kwargs["input"]
        self.assertIn("To: operator@example.org\n", message)
        self.assertIn("Subject: Testnet archive collection alerts\n", message)
        self.assertIn(json.dumps(alert, sort_keys=True, separators=(",", ":")), message)
        self.assertTrue(run.call_args.kwargs["check"])
        self.assertEqual(run.call_args.kwargs["timeout"], 30)

    def test_private_state_is_required(self):
        self.notify([{"kind": "first"}])
        self.state.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "private regular file"):
            self.notify([{"kind": "second"}])

    def test_notification_test_command(self):
        with patch.object(notifications, "send_notification_email") as send:
            self.assertEqual(notifications.main([
                "--test", "--recipient", "operator@example.org"]), 0)
        self.assertEqual(send.call_args.args[:2], ("operator@example.org", "test"))
        self.assertEqual(send.call_args.args[2][0]["kind"], "administrator-notification-test")

    def test_notification_test_requires_recipient(self):
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(SystemExit) as raised:
            notifications.main(["--test"])
        self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
