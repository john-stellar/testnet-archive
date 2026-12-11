"""Network-free checks for the local developer bootstrap contract."""

import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
  "local_bootstrap", Path(__file__).resolve().parents[1] / "tools/development/bootstrap.py"
)
bootstrap = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bootstrap)


class LocalDevelopmentTests(unittest.TestCase):
  def setUp(self):
    temporary = tempfile.TemporaryDirectory()
    self.addCleanup(temporary.cleanup)
    self.root = Path(temporary.name)
    (self.root / ".python-version").write_text("3.12\n")
    (self.root / ".node-version").write_text("22\n")

  def test_runtime_versions(self):
    bootstrap.check_versions(self.root, (3, 12, 9), "v22.16.0\n")
    with self.assertRaisesRegex(ValueError, "Python"):
      bootstrap.check_versions(self.root, (3, 13, 0), "v22.16.0")
    with self.assertRaisesRegex(ValueError, "Node.js"):
      bootstrap.check_versions(self.root, (3, 12, 0), "v20.16.0")

  @patch.object(bootstrap.venv, "EnvBuilder")
  @patch.object(bootstrap.subprocess, "check_output", return_value="v22.16.0")
  @patch.object(bootstrap.sys, "version_info", (3, 12, 9))
  def test_existing_environment_is_not_modified(self, node, builder):
    (self.root / ".venv").mkdir()
    with self.assertRaisesRegex(ValueError, "already exists"):
      bootstrap.bootstrap(self.root)
    builder.assert_not_called()

  @patch.object(bootstrap.subprocess, "run")
  @patch.object(bootstrap.venv, "EnvBuilder")
  @patch.object(bootstrap.subprocess, "check_output", return_value="v22.16.0")
  @patch.object(bootstrap.sys, "version_info", (3, 12, 9))
  def test_clean_environment_uses_all_dependency_profiles(self, node, builder, run):
    bootstrap.bootstrap(self.root)
    builder.return_value.create.assert_called_once_with(self.root / ".venv")
    install, check = [call.args[0] for call in run.call_args_list]
    self.assertEqual(install[1:4], ["-m", "pip", "install"])
    self.assertEqual(install[4:], [item for name in bootstrap.REQUIREMENTS
                                   for item in ("-r", str(self.root / name))])
    self.assertEqual(check, [install[0], "-m", "pip", "check"])
    self.assertTrue(all(call.kwargs["check"] for call in run.call_args_list))


if __name__ == "__main__":
  unittest.main()
