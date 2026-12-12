"""Offline checks for the public archive README."""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
README = ROOT / "README.md"


class ArchiveReadmeTest(unittest.TestCase):
    def test_public_navigation_precedes_operator_instructions(self):
        document = README.read_text(encoding="utf-8")
        self.assertLess(document.index("## Explore the historical archive"),
                        document.index("## Discover and collect public exports"))
        self.assertLess(document.index("## Public API"),
                        document.index("## Local development"))
        for page in ("resets", "coverage", "ledgers", "transactions",
                     "operations", "accounts", "assets", "contracts",
                     "downloads", "provenance", "verification", "status"):
            with self.subTest(page=page):
                self.assertIn(f"https://testnet.wooten.link/{page}.html", document)
                self.assertTrue((ROOT / "web" / f"{page}.html").is_file())

    def test_relative_documentation_links_resolve(self):
        document = README.read_text(encoding="utf-8")
        for target in re.findall(r"\]\(([^)]+)\)", document):
            if "://" in target or target.startswith("#"):
                continue
            with self.subTest(target=target):
                destination = (ROOT / target.split("#", 1)[0]).resolve()
                self.assertTrue(destination.is_relative_to(ROOT))
                self.assertTrue(destination.exists(), target)


if __name__ == "__main__":
    unittest.main()
