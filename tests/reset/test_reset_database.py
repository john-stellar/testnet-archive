"""Regression tests for the durable, upstream-only reset catalog."""

import io
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tests.test_inventory import EMPTY, OLDER, RESET, batch, listing
import reset_database as catalog


class ResetDatabaseTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.database = Path(folder.name) / "resets.sqlite3"

    def refresh(self, *pages):
        responses = iter(pages)
        rows = catalog.refresh(self.database, limit=2, opener=lambda url: next(responses))
        self.assertIsNone(next(responses, None))
        return {row["reset_date"]: row for row in rows}

    def test_pagination_empty_prefix_and_persistent_refresh(self):
        first = self.refresh(
            listing(resets=[RESET], token="next"),
            listing(resets=[EMPTY, OLDER]),
            listing(),
            listing(objects=[(OLDER, batch(2, 3), 10)]),
            listing(objects=[(RESET, batch(4, 5, "zstd"), 20)], token="more"),
            listing(objects=[(RESET, batch(8, 9), 30)]),
        )
        self.assertEqual(list(first), [EMPTY, OLDER, RESET])
        self.assertEqual(first[EMPTY]["batch_count"], 0)
        self.assertIsNone(first[EMPTY]["first_available_ledger"])
        self.assertEqual(first[RESET]["first_available_ledger"], 4)
        self.assertEqual(first[RESET]["last_available_ledger"], 9)
        self.assertEqual(first[RESET]["size_bytes"], 50)
        self.assertEqual(first[RESET]["source"], catalog.SOURCE)
        self.assertEqual(catalog.read(self.database), list(first.values()))

        second = self.refresh(
            listing(resets=[RESET]),
            listing(objects=[(RESET, batch(4, 5), 21)]),
        )
        self.assertEqual(len(second), 3)
        self.assertFalse(second[OLDER]["upstream_visible"])
        self.assertEqual(second[OLDER]["last_seen_at"], first[OLDER]["last_seen_at"])
        self.assertEqual(second[OLDER]["size_bytes"], 10)
        self.assertEqual(second[RESET]["first_seen_at"], first[RESET]["first_seen_at"])
        self.assertEqual(second[RESET]["last_available_ledger"], 5)
        self.assertTrue(second[RESET]["upstream_visible"])

        third = self.refresh(listing(resets=[OLDER]), listing())
        self.assertTrue(third[OLDER]["upstream_visible"])
        self.assertEqual(third[OLDER]["first_seen_at"], first[OLDER]["first_seen_at"])
        self.assertEqual(third[OLDER]["batch_count"], 0)
        self.assertFalse(third[RESET]["upstream_visible"])

    def test_failed_later_page_does_not_change_catalog(self):
        self.refresh(listing(resets=[OLDER]), listing())
        before = catalog.read(self.database)
        with self.assertRaises(catalog.ET.ParseError):
            self.refresh(
                listing(resets=[OLDER, RESET]),
                listing(),
                listing(token="more"),
                io.BytesIO(b"not XML"),
            )
        self.assertEqual(catalog.read(self.database), before)

    def test_database_error_rolls_back_all_changes(self):
        self.refresh(listing(resets=[OLDER]), listing())
        before = catalog.read(self.database)
        inventory = {"source": catalog.SOURCE, "resets": {
            RESET: {"batch_count": 1, "size_bytes": -1,
                    "first_available_ledger": 2, "last_available_ledger": 3},
        }}
        with patch.object(catalog.archive, "inventory", return_value=inventory):
            with self.assertRaises(sqlite3.IntegrityError):
                catalog.refresh(self.database)
        self.assertEqual(catalog.read(self.database), before)

    def test_offline_read_cli_does_not_create_missing_database(self):
        with self.assertRaises(sqlite3.OperationalError):
            catalog.read(self.database)
        self.assertFalse(self.database.exists())
        self.refresh(listing(resets=[RESET]), listing())
        output = io.StringIO()
        with patch.object(sys, "argv", ["reset_database.py", "--database",
                                        str(self.database), "--list"]), \
                patch.object(catalog.archive, "inventory") as scan, redirect_stdout(output):
            self.assertEqual(catalog.main(), 0)
            scan.assert_not_called()
        self.assertEqual(json.loads(output.getvalue())["resets"], catalog.read(self.database))


if __name__ == "__main__":
    unittest.main()
