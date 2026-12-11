"""Detect accidental removal of the existing archival regression suites.

This is a file-retention floor, not a substitute for executing the tests.
When moving or replacing a test, review the baseline change alongside
the equivalent coverage and its CI entry point.
"""

import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BASELINE = Path(__file__).with_name("regression-baseline.txt")


def retention_failures(root, paths):
    failures = []
    for name in paths:
        path = root / name
        if path.is_symlink() or not path.is_file():
            failures.append(f"{name}: missing regular file")
        elif path.name != "__init__.py" and not path.read_bytes().strip():
            failures.append(f"{name}: empty regression file")
    return failures


class RegressionRetentionTests(unittest.TestCase):
    def test_preserved_regression_inventory(self):
        paths = [
            line for line in BASELINE.read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("#")
        ]
        self.assertTrue(paths)
        self.assertEqual(paths, sorted(set(paths)))
        self.assertTrue(all(
            name.startswith("tests/") and ".." not in Path(name).parts
            for name in paths
        ))
        self.assertEqual(retention_failures(ROOT, paths), [])

    def test_missing_or_empty_files_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "tests").mkdir()
            (root / "tests" / "__init__.py").touch()
            (root / "tests" / "test_empty.py").touch()
            (root / "tests" / "test_present.py").write_text(
                "fixture", encoding="utf-8"
            )
            self.assertEqual(retention_failures(root, [
                "tests/__init__.py",
                "tests/test_empty.py",
                "tests/test_missing.py",
                "tests/test_present.py",
            ]), [
                "tests/test_empty.py: empty regression file",
                "tests/test_missing.py: missing regular file",
            ])
