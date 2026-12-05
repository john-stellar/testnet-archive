"""Check inclusive interval classification and strict snapshot parsing."""

import json
from pathlib import Path
import tempfile
import unittest

from import_selection_coverage import classify, read_imported_coverage, source_ranges


class ImportSelectionCoverageTest(unittest.TestCase):
    def test_overlaps_adjacency_and_reset_isolation(self):
        ranges = source_ranges([
            ("2024-12-18", 2, 4),
            ("2024-12-18", 3, 9),
            ("2024-12-18", 10, 20),
            ("2024-12-18", 24, 25),
            ("2025-06-18", 2, 3),
        ])
        self.assertEqual(ranges, {"2024-12-18": [(2, 20), (24, 25)],
                                  "2025-06-18": [(2, 3)]})
        self.assertEqual(classify(ranges["2024-12-18"], [(1, 2), (18, 24)]),
                         ([(2, 2), (18, 24)], [(3, 17), (25, 25)], []))
        self.assertEqual(classify(ranges["2025-06-18"], []),
                         ([], [(2, 3)], []))
        with self.assertRaises(ValueError):
            source_ranges([("2024-12-18", 10, 2)])

    def test_uint32_and_unknown_imported(self):
        last = 2**32 - 1
        listed = [(2, 2), (last, last)]
        self.assertEqual(classify(listed, [(3, last - 1)]),
                         ([(3, last - 1)], listed, []))
        self.assertEqual(classify(listed, None), (None, listed, [(3, last - 1)]))
        self.assertEqual(classify(listed, []), ([], listed, [(3, last - 1)]))

    def test_snapshot_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "coverage.json"
            self.assertIsNone(read_imported_coverage(path))
            schema = "stellar-testnet-archive-coverage-v1"
            for ranges in ([], [[True, 5]], [[2, 1]], [[2, 2**32]], [[2]], "2-5"):
                path.write_text(json.dumps({"schema": schema, "resets": [
                    {"reset_date": "2025-06-18", "ranges": ranges}]}), encoding="utf-8")
                self.assertIsNone(read_imported_coverage(path))
            path.write_text('{"schema":"wrong","schema":"' + schema + '","resets":[]}',
                            encoding="utf-8")
            self.assertIsNone(read_imported_coverage(path))
            reset = {"reset_date": "2025-06-18", "ranges": [[2, 10], [8, 20]]}
            path.write_text(json.dumps({"schema": schema, "resets": [reset, reset]}), encoding="utf-8")
            self.assertIsNone(read_imported_coverage(path))
            path.write_text(json.dumps({"schema": schema, "resets": [reset]}), encoding="utf-8")
            self.assertEqual(read_imported_coverage(path), {"2025-06-18": [(2, 20)]})
            path.write_text(json.dumps({"schema": schema, "resets": []}), encoding="utf-8")
            self.assertEqual(read_imported_coverage(path), {})
