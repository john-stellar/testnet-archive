"""Check the discoverability and local references of the acceptance guide."""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "research/public/production-acceptance.md"


class ProductionAcceptanceDocumentationTest(unittest.TestCase):
    def test_relative_links_resolve_inside_checkout(self):
        targets = re.findall(r"\]\(([^)]+)\)", GUIDE.read_text(encoding="utf-8"))
        self.assertTrue(targets)
        for target in targets:
            with self.subTest(target=target):
                destination = (GUIDE.parent / target.split("#", 1)[0]).resolve()
                self.assertTrue(destination.is_relative_to(ROOT))
                self.assertTrue(destination.is_file(), target)

    def test_smoke_guide_links_to_acceptance(self):
        self.assertIn(
            "(production-acceptance.md)",
            (GUIDE.parent / "deployment-smoke.md").read_text(encoding="utf-8"),
        )


if __name__ == "__main__":
    unittest.main()
