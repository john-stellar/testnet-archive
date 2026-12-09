"""CSV encoding and representation-selector edge cases."""
import csv
import io
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from public_query_exports import csv_cell, export_response, split_export_query


class PublicQueryExportsTest(unittest.TestCase):
    def test_csv_escaping_and_formula_safety(self):
        for value in ("=1+1", "+1", "-1", "@SUM(1)", " =1", "\ttext", "\ntext"):
            self.assertEqual(csv_cell(value), "'" + value)
        self.assertEqual(csv_cell(-1), -1)
        self.assertEqual(csv_cell(None), "")
        self.assertEqual(csv_cell([]), "[]")
        payload = {
            "source": "source", "scope": 'comma, quote " and newline\n',
            "scan_id": 5, "observed_at": "now",
            "objects": [{"object_key": "unicode-雪"}],
        }
        raw, _, _ = export_response("/api/v1/source-inventory", payload, "csv")
        row = next(csv.DictReader(io.StringIO(raw.decode("utf-8"))))
        self.assertEqual(row["scope"], payload["scope"])
        self.assertEqual(row["object_key"], "unicode-雪")

    def test_query_selector(self):
        self.assertEqual(split_export_query("limit=1"), ("limit=1", None))
        self.assertEqual(split_export_query("format=csv&limit=1"), ("limit=1", "csv"))
        for invalid in ("format", "format=csv&", "format=csv&%66ormat=json",
                        "format=invalid", "format=csv&reset=%FF"):
            with self.assertRaises(ValueError):
                split_export_query(invalid)
