"""Offline checks for the contributor guide and its discoverability."""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "CONTRIBUTING.md"


class ContributorDocumentationTest(unittest.TestCase):
    def test_relative_links_resolve_inside_checkout(self):
        targets = re.findall(r"\]\(([^)]+)\)", GUIDE.read_text(encoding="utf-8"))
        self.assertTrue(targets, "Contributor guide must link to project procedures")
        for target in targets:
            if "://" in target or target.startswith("#"):
                continue
            with self.subTest(target=target):
                destination = (GUIDE.parent / target.split("#", 1)[0]).resolve()
                self.assertTrue(destination.is_relative_to(ROOT))
                self.assertTrue(destination.is_file(), target)

    def test_readme_links_to_contributor_guide(self):
        self.assertIn(
            "(CONTRIBUTING.md)",
            (ROOT / "README.md").read_text(encoding="utf-8"),
        )


if __name__ == "__main__":
    unittest.main()
