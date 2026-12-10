"""Regression coverage for public list sorting, validation, and continuation."""

from datetime import date
import unittest
from urllib.parse import urlencode

from tests.public.test_public_reset_coverage import ResetCoverageAPITest as ResetFixture
from tests.source.test_source_inventory_api import InventoryAPITest as InventoryFixture
from tests.test_inventory import RESET, OLDER, batch, listing

from archive_pagination import Cursor, _statement, ledger_page


class ResetListTest(unittest.TestCase):
    setUp = ResetFixture.setUp
    serve = ResetFixture.serve
    request = ResetFixture.request

    def test_sorted_cursor_walk(self):
        for route in ("/api/v1/resets", "/api/v1/coverage"):
            for sort in ("asc", "desc"):
                with self.subTest(route=route, sort=sort):
                    status, whole, _ = self.request(route + "?sort=" + sort)
                    self.assertEqual(status, 200)
                    expected = whole["resets"]
                    self.assertEqual([row["reset_date"] for row in expected],
                                     sorted((row["reset_date"] for row in expected),
                                            reverse=sort == "desc"))
                    query = {"limit": 1, "sort": sort}
                    seen = []
                    while True:
                        status, page, _ = self.request(route + "?" + urlencode(query))
                        self.assertEqual(status, 200)
                        seen.extend(page["resets"])
                        token = page["next_cursor"]
                        if token is None:
                            break
                        self.assertLess(len(seen), len(expected))
                        query["cursor"] = token
                        query["limit"] = 2
                    self.assertEqual(seen, expected)

    def test_cursor_scope_and_change(self):
        route = "/api/v1/coverage"
        token = self.request(route + "?limit=1")[1]["next_cursor"]
        for path, query in ((route, {"sort": "desc"}), (route, {"reset": RESET}),
                            ("/api/v1/resets", {})):
            self.assertEqual(self.request(path + "?" + urlencode(
                {**query, "cursor": token}))[0], 400)
        self.imported.unlink()
        self.assertEqual(self.request(route + "?" + urlencode({"cursor": token}))[0], 409)
        for query in ("limit=0", "limit=1001", "sort=random", "sort=asc&sort=desc",
                      "cursor=e30", "cursor="):
            self.assertEqual(self.request(route + "?" + query)[0], 400)


class InventorySortTest(unittest.TestCase):
    setUp = InventoryFixture.setUp
    scan = InventoryFixture.scan
    request = InventoryFixture.request

    def test_descending_keyset_and_scope(self):
        key = batch(2, 3)
        self.scan(listing(resets=[OLDER, RESET]), listing(objects=[(OLDER, key, 10)]),
                  listing(objects=[(RESET, key, 20), (RESET, batch(4, 5), 30)]))
        ascending = self.request()[1]["objects"]
        query = {"sort": "desc", "limit": 1}
        seen = []
        while True:
            status, page, _ = self.request("?" + urlencode(query))
            self.assertEqual(status, 200)
            seen.extend(page["objects"])
            token = page["next_cursor"]
            if token is None:
                break
            self.assertLess(len(seen), len(ascending))
            self.assertEqual(self.request("?" + urlencode({"cursor": token}))[0], 400)
            query["cursor"] = token
        self.assertEqual(seen, list(reversed(ascending)))
        self.assertEqual(self.request("?sort=other")[0], 400)

    def test_postgres_sort_scope_and_seek(self):
        reset = date(2026, 8, 14)
        columns = ("reset_date", "ledger_sequence")
        sql, args = _statement("archive_ledger_headers", columns, columns,
                               None, None, None, (reset, 2), 3, "asc")
        self.assertIn("(reset_date, ledger_sequence) > (%s, %s)", sql)
        self.assertIn("reset_date ASC, ledger_sequence ASC", sql)
        self.assertEqual(args, (reset, 2, 4))
        with self.assertRaises(ValueError):
            ledger_page(None, sort="asc", cursor=Cursor(("ledgers", None, None), (reset, 2)))
        with self.assertRaises(ValueError):
            ledger_page(None, sort="random")
