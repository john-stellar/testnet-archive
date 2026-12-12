"""Keep the operational incident runbook discoverable and its local links valid."""

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUNBOOK = ROOT / "deploy" / "incident-recovery.md"


class IncidentRunbookTests(unittest.TestCase):
    def test_runbook_is_linked_from_deployment_map(self):
        self.assertIn(
            "(incident-recovery.md)",
            (ROOT / "deploy" / "README.md").read_text(encoding="utf-8"),
        )

    def test_runbook_local_links_resolve(self):
        content = RUNBOOK.read_text(encoding="utf-8")
        links = re.findall(r"\]\(([^)]+)\)", content)
        self.assertTrue(links)
        for link in links:
            with self.subTest(link=link):
                path, _, anchor = link.partition("#")
                target = (RUNBOOK.parent / path).resolve()
                self.assertTrue(target.is_relative_to(ROOT))
                self.assertTrue(target.is_file(), link)
                if anchor:
                    headings = re.findall(
                        r"^#{1,6} (.+)$",
                        target.read_text(encoding="utf-8"),
                        re.MULTILINE,
                    )
                    slugs = {
                        re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-")
                        for heading in headings
                    }
                    self.assertIn(anchor, slugs)
