"""Offline checks for the public browsing and search guide."""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "research" / "public" / "browsing-and-searching.md"


class PublicBrowsingDocumentationTest(unittest.TestCase):
    def test_relative_links_resolve_inside_checkout(self):
        for target in re.findall(r"\]\(([^)]+)\)", GUIDE.read_text(encoding="utf-8")):
            if "://" in target or target.startswith("#"):
                continue
            with self.subTest(target=target):
                destination = (GUIDE.parent / target.split("#", 1)[0]).resolve()
                self.assertTrue(destination.is_relative_to(ROOT))
                self.assertTrue(destination.is_file(), target)

    def test_readme_links_to_guide(self):
        self.assertIn(
            "(research/public/browsing-and-searching.md)",
            (ROOT / "README.md").read_text(encoding="utf-8"),
        )


if __name__ == "__main__":
    unittest.main()
