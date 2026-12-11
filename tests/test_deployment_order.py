"""Check release sequencing without deploying or accessing credentials."""

import fcntl
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "deploy/release-order.py"
REVISION = "a" * 40
EXPECTED = ["preflight", "drain-writers", "backup", "migrate", "deploy-api",
            "verify-api", "deploy-worker", "verify-worker", "promote-frontend",
            "verify-frontend"]


class DeploymentOrderTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.lock = self.root / "release.lock"
        self.log = self.root / "stages"
        self.failure = self.root / "failure"
        self.adapter = self.root / "adapter"
        self.adapter.write_text(
            "#!/bin/sh\n"
            'printf "%s %s %s\\n" "$1" "$2" "$3" >> "$(dirname "$0")/stages"\n'
            'if [ -f "$(dirname "$0")/failure" ] && '
            '[ "$(cat "$(dirname "$0")/failure")" = "$3" ]; then exit 7; fi\n'
            "exit 0\n")
        self.adapter.chmod(0o700)

    def run_release(self, revision=REVISION, environment="staging"):
        return subprocess.run([sys.executable, str(SCRIPT), "--adapter", str(self.adapter),
                               "--environment", environment, "--revision", revision,
                               "--lock", str(self.lock)], capture_output=True, text=True)

    def assert_stages(self, stages, environment="staging"):
        actual = self.log.read_text().splitlines() if self.log.exists() else []
        self.assertEqual(actual, [f"{environment} {REVISION} {stage}" for stage in stages])

    def test_complete_order_and_revision_binding(self):
        self.assertEqual(self.run_release(environment="production").returncode, 0)
        self.assert_stages(EXPECTED, "production")

    def test_each_failure_blocks_every_later_stage(self):
        for index, stage in enumerate(EXPECTED):
            with self.subTest(stage=stage):
                self.log.unlink(missing_ok=True)
                self.failure.write_text(stage)
                result = self.run_release()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"stopped at {stage}", result.stderr)
                self.assert_stages(EXPECTED[:index + 1])
        self.failure.unlink()
        self.log.unlink()
        self.assertEqual(self.run_release().returncode, 0)
        self.assert_stages(EXPECTED)

    def test_concurrent_release_is_rejected(self):
        with self.lock.open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertNotEqual(self.run_release().returncode, 0)
            self.assert_stages([])
        self.assertEqual(self.run_release().returncode, 0)
        self.assert_stages(EXPECTED)

    def test_invalid_revision_or_environment_cannot_start(self):
        self.assertNotEqual(self.run_release(revision="main").returncode, 0)
        self.assertNotEqual(self.run_release(environment="unknown").returncode, 0)
        self.assert_stages([])

    def test_missing_adapter_fails_closed(self):
        self.adapter.unlink()
        self.assertNotEqual(self.run_release().returncode, 0)
        self.assert_stages([])


if __name__ == "__main__":
    unittest.main()
