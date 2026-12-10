"""Offline monetary budget preflight tests."""

import json
import unittest

from import_budget import (ImportBudget, STORAGE_LIMIT, STORAGE_RATE,
                           PROCESSING_LIMIT, PROCESSING_RATE)
import tests.imports.test_import_object_resolution as resolution


def policy(**overrides):
    return ImportBudget.from_settings({
        STORAGE_LIMIT: "1.00", STORAGE_RATE: "0.50",
        PROCESSING_LIMIT: "2.00", PROCESSING_RATE: "1",
        **overrides,
    })


def plan(size, gaps=False):
    return {"objects": [{"size_bytes": size}], "missing_ranges": [{}] if gaps else []}


class BudgetTests(unittest.TestCase):
    def test_exact_boundary_and_independent_caps(self):
        status, result = policy().apply(plan(2 * 10**9))
        self.assertEqual(status, "200 OK")
        self.assertEqual([row["estimated_usd"] for row in result["budget"]["checks"]],
                         ["1.00", "2.00"])
        self.assertEqual(policy().apply(plan(2 * 10**9 + 1))[0], "422 Unprocessable Entity")
        status, result = policy(**{PROCESSING_LIMIT: "3"}).apply(plan(2 * 10**9 + 1))
        self.assertEqual(status, "422 Unprocessable Entity")
        self.assertEqual([row["status"] for row in result["budget"]["checks"]],
                         ["exceeded", "within_budget"])
        self.assertEqual(result["budget"]["checks"][0]["estimated_usd"], "1.01")

    def test_zero_and_missing_history(self):
        zero = policy(**{STORAGE_LIMIT: "0", PROCESSING_LIMIT: "0"})
        self.assertEqual(zero.apply(plan(0))[0], "200 OK")
        self.assertEqual(zero.apply(plan(1))[0], "422 Unprocessable Entity")
        status, result = zero.apply(plan(0, gaps=True))
        self.assertEqual(status, "422 Unprocessable Entity")
        self.assertIn("uncovered history", result["error"])
        self.assertEqual(result["budget"]["checks"][0]["status"], "incomplete")
        self.assertNotIn("objects", result)

    def test_config_validation_and_disabled_policy(self):
        for settings in ({STORAGE_LIMIT: "1"}, {PROCESSING_RATE: "2"},
                         {STORAGE_LIMIT: "1.001", STORAGE_RATE: "1"},
                         {PROCESSING_LIMIT: "NaN", PROCESSING_RATE: "1"},
                         {STORAGE_LIMIT: "1", STORAGE_RATE: "-1"},
                         {STORAGE_LIMIT: "1", STORAGE_RATE: True}):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                ImportBudget.from_settings(settings)
        original = plan(1, gaps=True)
        self.assertEqual(ImportBudget.from_settings({}).apply(original), ("200 OK", original))

    def test_authenticated_resolver_uses_operator_policy_and_gross_bytes(self):
        fixture = resolution.ImportObjectResolutionTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.settings.update({STORAGE_LIMIT: "0.01", STORAGE_RATE: "50000",
                                 PROCESSING_LIMIT: "0.01", PROCESSING_RATE: "50000"})
        ranges = [resolution.interval(fixture.reset, 5, 9),
                  resolution.interval(fixture.reset, 8, 10)]
        accepted = fixture.page(ranges)
        self.assertEqual(accepted["status"], "200 OK")
        budget = json.loads(accepted["body"])["budget"]
        self.assertEqual(budget["compressed_bytes"], 200)
        self.assertEqual([row["estimated_usd"] for row in budget["checks"]], ["0.01", "0.01"])
        fixture.settings[PROCESSING_LIMIT] = "0"
        rejected = fixture.page(ranges)
        self.assertEqual(rejected["status"], "422 Unprocessable Entity")
        self.assertNotIn("objects", json.loads(rejected["body"]))
        self.assertEqual(fixture.page(ranges, HTTP_AUTHORIZATION="")["status"], "401 Unauthorized")
        fixture.settings[PROCESSING_LIMIT] = "0.01"
        self.assertEqual(fixture.page()["status"], "422 Unprocessable Entity")
