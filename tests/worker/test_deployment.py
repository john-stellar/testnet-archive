"""Offline checks for the operator-run worker deployment entry point."""

import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "deploy_worker", ROOT / "deploy/systemd/deploy-worker.py")
deployment = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(deployment)


class WorkerDeploymentTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.checkout = self.home / ".local/share/testnet-archive"
        self.config = self.home / ".config"
        self.source = self.checkout / "deploy/systemd" / deployment.UNIT
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes((ROOT / "deploy/systemd" / deployment.UNIT).read_bytes())
        self.python = self.checkout / ".venv/bin/python"
        self.python.parent.mkdir(parents=True)
        self.python.touch()
        self.python.chmod(0o700)
        self.destination = self.config / "systemd/user" / deployment.UNIT
        self.run = Mock(return_value=subprocess.CompletedProcess([], 0, stdout="yes\n"))

    def deploy(self, uid=1000):
        deployment.deploy(self.checkout, self.home, self.config, uid, self.run)

    def test_activation_and_repeat_preserve_unit_and_dropins(self):
        dropin = self.destination.parent / (deployment.UNIT + ".d") / "override.conf"
        dropin.parent.mkdir(parents=True)
        dropin.write_text("[Service]\nRestartSec=20s\n")
        self.deploy()
        inode = self.destination.stat().st_ino
        self.assertEqual(self.destination.read_bytes(), self.source.read_bytes())
        self.assertEqual(self.destination.stat().st_mode & 0o777, 0o644)
        expected = [
            ["loginctl", "show-user", "1000", "--property=Linger", "--value"],
            ["systemctl", "--user", "show", "--property=Version"],
            [str(self.python), "-u", "tools/imports/job-worker.py", "--help"],
            ["systemctl", "--user", "daemon-reload"],
            ["systemctl", "--user", "enable", deployment.UNIT],
            ["systemctl", "--user", "restart", deployment.UNIT],
            ["systemctl", "--user", "is-enabled", "--quiet", deployment.UNIT],
            ["systemctl", "--user", "is-active", "--quiet", deployment.UNIT],
        ]
        self.assertEqual([call.args[0] for call in self.run.call_args_list], expected)
        self.run.reset_mock()
        self.deploy()
        self.assertEqual(self.destination.stat().st_ino, inode)
        self.assertEqual(dropin.read_text(), "[Service]\nRestartSec=20s\n")
        self.assertEqual([call.args[0] for call in self.run.call_args_list], expected)

    def test_preflight_refuses_root_missing_python_and_no_linger(self):
        with self.assertRaises(ValueError):
            self.deploy(uid=0)
        self.python.chmod(0o600)
        with self.assertRaises(ValueError):
            self.deploy()
        self.run.assert_not_called()
        self.python.chmod(0o700)
        self.run.return_value.stdout = "no\n"
        with self.assertRaises(ValueError):
            self.deploy()
        self.assertFalse(self.destination.exists())
        self.assertEqual(self.run.call_count, 1)

    def test_refuses_custom_unit_and_symlink(self):
        self.destination.parent.mkdir(parents=True)
        self.destination.write_text("custom unit")
        with self.assertRaises(ValueError):
            self.deploy()
        self.assertEqual(self.destination.read_text(), "custom unit")
        self.destination.unlink()
        self.destination.symlink_to(self.source)
        with self.assertRaises(ValueError):
            self.deploy()
        self.run.assert_not_called()

    def test_activation_failure_is_not_reported_as_success(self):
        def run(args, **kwargs):
            if "restart" in args:
                raise subprocess.CalledProcessError(1, args)
            return subprocess.CompletedProcess(args, 0, stdout="yes\n")

        self.run.side_effect = run
        with self.assertRaises(subprocess.CalledProcessError):
            self.deploy()
        self.assertEqual(self.run.call_args.args[0],
                         ["systemctl", "--user", "restart", deployment.UNIT])


if __name__ == "__main__":
    unittest.main()
