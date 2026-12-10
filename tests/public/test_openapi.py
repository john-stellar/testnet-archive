"""Keep the published OpenAPI contract aligned with the public HTTP service."""
import json
from pathlib import Path
import unittest

import tests.source.test_inventory_api as inventory
import tests.public.test_reset_coverage as coverage

SPEC = json.loads((Path(__file__).resolve().parents[2] / "web" / "openapi.json").read_text(
    encoding="utf-8"
))


class OpenAPIContractTest(unittest.TestCase):
    def resolve(self, schema):
        if "$ref" in schema:
            self.assertTrue(schema["$ref"].startswith("#/"))
            target = SPEC
            for part in schema["$ref"][2:].split("/"):
                target = target[part]
            return target
        return schema

    def assert_schema(self, value, schema):
        schema = self.resolve(schema)
        if value is None:
            self.assertTrue(schema.get("nullable"), schema)
            return
        kind = schema["type"]
        self.assertIs(type(value), {"object": dict, "array": list, "string": str,
                                    "integer": int, "boolean": bool}[kind])
        if "enum" in schema:
            self.assertIn(value, schema["enum"])
        if kind == "object":
            self.assertEqual(set(value), set(schema["required"]))
            for key, item in value.items():
                self.assert_schema(item, schema["properties"][key])
        elif kind == "array":
            self.assertGreaterEqual(len(value), schema.get("minItems", 0))
            if "maxItems" in schema:
                self.assertLessEqual(len(value), schema["maxItems"])
            for item in value:
                self.assert_schema(item, schema["items"])
        elif kind == "integer" and "minimum" in schema:
            self.assertGreaterEqual(value, schema["minimum"])

    def check_response(self, path, request):
        for method in ("get", "head"):
            status, body, headers = request(method.upper())
            response = SPEC["paths"][path][method]["responses"][str(status)]
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
            if method == "head":
                self.assertIsNone(body)
                self.assertNotIn("content", response)
            else:
                self.assert_schema(body, response["content"]["application/json"]["schema"])

    def test_operations_and_parameters(self):
        self.assertEqual(SPEC["openapi"], "3.0.3")
        paths = SPEC["paths"]
        self.assertEqual(set(paths), {
            inventory.api.ROUTE, inventory.api.LIVENESS_ROUTE, inventory.api.READINESS_ROUTE,
            coverage.coverage.RESETS_ROUTE,
            coverage.coverage.RESETS_ROUTE + "/{reset}", coverage.coverage.COVERAGE_ROUTE,
            coverage.coverage.COVERAGE_ROUTE + "/{reset}",
        })
        ids = set()
        for path, operations in paths.items():
            self.assertEqual(set(operations), {"get", "head"})
            for operation in operations.values():
                self.assertNotIn(operation["operationId"], ids)
                ids.add(operation["operationId"])
                params = [self.resolve(p) for p in operation["parameters"]]
                if path == inventory.api.ROUTE:
                    self.assertEqual({p["name"] for p in params},
                                     {"reset", "status", "limit", "cursor", "offset", "scan_id", "sort"})
                elif path in (inventory.api.LIVENESS_ROUTE, inventory.api.READINESS_ROUTE):
                    self.assertEqual(params, [])
                elif "{reset}" in path:
                    self.assertEqual([(p["name"], p["in"], p["required"]) for p in params],
                                     [("reset", "path", True)])
                else:
                    self.assertEqual({(p["name"], p["in"]) for p in params},
                                     {(name, "query") for name in ("reset", "limit", "sort", "cursor")})

    def test_health_responses(self):
        fixture = inventory.InventoryAPITest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        for path in (inventory.api.LIVENESS_ROUTE, inventory.api.READINESS_ROUTE):
            self.check_response(path, lambda method: fixture.request(method=method, route=path))
            self.check_response(path, lambda method: fixture.request("?unexpected=1", method=method, route=path))
        fixture.scan(inventory.listing(resets=[inventory.RESET]),
                     inventory.listing(objects=[(inventory.RESET, inventory.batch(2, 3), 10)]))
        path = inventory.api.READINESS_ROUTE
        self.check_response(path, lambda method: fixture.request(method=method, route=path))

    def test_inventory_responses(self):
        fixture = inventory.InventoryAPITest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        path = inventory.api.ROUTE
        self.check_response(path, lambda method: fixture.request(method=method))
        fixture.scan(inventory.listing(resets=[inventory.RESET]),
                     inventory.listing(objects=[(inventory.RESET, inventory.batch(2, 3), 10),
                                                (inventory.RESET, inventory.batch(4, 5), 20)]))
        for query in ("?limit=1", "?limit=0", "?scan_id=999"):
            self.check_response(path, lambda method: fixture.request(query, method=method))

    def test_reset_and_coverage_responses(self):
        fixture = coverage.ResetCoverageAPITest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        for path in (coverage.coverage.RESETS_ROUTE, coverage.coverage.COVERAGE_ROUTE):
            self.check_response(path, lambda method: fixture.request(path, method))
            self.check_response(path + "/{reset}", lambda method: fixture.request(
                path + "/" + coverage.RESET, method))
            self.check_response(path + "/{reset}", lambda method: fixture.request(
                path + "/2026-01-01", method))
            self.check_response(path, lambda method: fixture.request(path + "?unknown=1", method))
        fixture.imported.unlink()
        self.check_response(coverage.coverage.COVERAGE_ROUTE,
                            lambda method: fixture.request(coverage.coverage.COVERAGE_ROUTE, method))
        fixture.resets_db.unlink()
        self.check_response(coverage.coverage.RESETS_ROUTE,
                            lambda method: fixture.request(coverage.coverage.RESETS_ROUTE, method))


if __name__ == "__main__":
    unittest.main()
