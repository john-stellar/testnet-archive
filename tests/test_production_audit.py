"""Ensure the final audit remains discoverable and evidence-based."""

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class ProductionAuditTests(unittest.TestCase):
    def test_audit_discovery_and_local_references(self):
        audit = ROOT / "deploy" / "production-audit.md"
        text = audit.read_text(encoding="utf-8")
        self.assertIn("(production-audit.md)", (audit.parent / "README.md").read_text(encoding="utf-8"))
        for target in re.findall(r"\]\(([^)]+)\)", text):
            if "://" not in target:
                with self.subTest(target=target):
                    self.assertTrue((audit.parent / target.split("#", 1)[0]).is_file())

    def test_all_acceptance_gates_have_evidence_requirements(self):
        text = (ROOT / "deploy" / "production-audit.md").read_text(encoding="utf-8")
        gates = re.findall(r"^\| ([FS]\d+) — ", text, re.MULTILINE)
        self.assertEqual(gates, [f"F{i}" for i in range(1, 7)] + [f"S{i}" for i in range(1, 5)])
        self.assertIn("Reject acceptance if any required gate is failed or", text)
        self.assertIn("unverified", text)
