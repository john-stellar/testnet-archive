"""Keep the security reporting policy discoverable in the repository."""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class SecurityPolicyTests(unittest.TestCase):
    def test_policy_links_and_private_reporting_route(self):
        policy = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("(SECURITY.md)", readme)
        self.assertIn(
            "https://github.com/john-stellar/testnet-archive/security/advisories/new",
            policy,
        )
        self.assertIn("(deploy/incident-recovery.md)", policy)
        self.assertTrue((ROOT / "deploy" / "incident-recovery.md").is_file())
        self.assertIn("only a generic request for a private security contact", policy)
        self.assertIn("does not enable GitHub settings", policy)
