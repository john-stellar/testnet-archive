"""Exercise rollback release-history checks against a disposable Git history."""

import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "rollback_preflight", ROOT / "deploy/rollback-preflight.py")
rollback = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(rollback)


class RollbackPreflightTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Rollback test")
        self.git("config", "user.email", "test@example.invalid")
        self.target = self.commit("migrations/postgresql/0001.sql", "SELECT 1;\n")
        self.current = self.commit("web/index.html", "new release\n")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args],
                                       text=True).strip()

    def commit(self, path, content):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding="utf-8")
        self.git("add", path)
        self.git("commit", "-qm", "test release")
        return self.git("rev-parse", "HEAD")

    def test_application_only_rollback_is_read_only(self):
        before = self.git("status", "--porcelain")
        rollback.preflight(self.root, self.current, self.target)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.current)
        self.assertEqual(self.git("status", "--porcelain"), before)

    def test_migration_or_runner_change_blocks(self):
        changed = self.commit("migrations/postgresql/0002.sql", "SELECT 2;\n")
        with self.assertRaisesRegex(ValueError, "Migration changes"):
            rollback.preflight(self.root, changed, self.current)
        runner = self.commit("tools/database/migrations.py", "# changed\n")
        with self.assertRaisesRegex(ValueError, "Migration changes"):
            rollback.preflight(self.root, runner, changed)

    def test_invalid_missing_same_and_forward_targets_block(self):
        for target in ("HEAD", "0" * 40, self.current):
            with self.subTest(target=target), self.assertRaises(ValueError):
                rollback.preflight(self.root, self.current, target)
        with self.assertRaisesRegex(ValueError, "ancestor"):
            rollback.preflight(self.root, self.target, self.current)
        self.git("checkout", "--detach", self.target)
        sibling = self.commit("web/index.html", "different release\n")
        with self.assertRaisesRegex(ValueError, "ancestor"):
            rollback.preflight(self.root, self.current, sibling)


if __name__ == "__main__":
    unittest.main()
