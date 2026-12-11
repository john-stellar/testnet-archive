"""Offline checks for local references in the infrastructure runbook."""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
RUNBOOK = ROOT / "deploy" / "README.md"


class InfrastructureDocumentationTest(unittest.TestCase):
    def test_relative_links_resolve_inside_checkout(self):
        document = RUNBOOK.read_text(encoding="utf-8")
        for target in re.findall(r"\]\(([^)]+)\)", document):
            if "://" in target or target.startswith("#"):
                continue
            with self.subTest(target=target):
                destination = (RUNBOOK.parent / target.split("#", 1)[0]).resolve()
                self.assertTrue(destination.is_relative_to(ROOT))
                self.assertTrue(destination.exists(), target)

    def test_root_readme_links_to_infrastructure_runbook(self):
        self.assertIn("(deploy/README.md)",
                      (ROOT / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
