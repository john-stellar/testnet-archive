"""Offline regression coverage for complete public batch inventories."""
import io
import json
import sys
import unittest
import urllib.parse
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import testnet_archive as archive

RESET = "2026-08-14"
OLDER = "2026-05-15"
EMPTY = "2026-02-13"


def batch(first, last, suffix="zst"):
    return f"{2**32 - 1 - first:08X}--{first}-{last}.xdr.{suffix}"


def listing(*, resets=(), objects=(), token=None):
    parts = ['<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">']
    for reset in resets:
        parts.append(f"<CommonPrefixes><Prefix>{archive.PREFIX}{reset}/</Prefix></CommonPrefixes>")
    for reset, key, size in objects:
        parts.append(f"<Contents><Key>{archive.PREFIX}{reset}/{escape(key)}</Key><Size>{size}</Size></Contents>")
    if token is not None:
        parts.append(f"<IsTruncated>true</IsTruncated><NextContinuationToken>{escape(token)}</NextContinuationToken>")
    else:
        parts.append("<IsTruncated>false</IsTruncated>")
    return io.BytesIO(("".join(parts) + "</ListBucketResult>").encode())


class InventoryTest(unittest.TestCase):
    def test_all_pages_and_independent_reset_coverage(self):
        pages = {
            (None, None): listing(resets=[RESET], token="reset+2"),
            (None, "reset+2"): listing(resets=[OLDER, EMPTY]),
            (RESET, None): listing(objects=[(RESET, batch(8, 10), 30)], token="batch+2"),
            (RESET, "batch+2"): listing(objects=[
                (RESET, batch(4, 6), 20),
                (RESET, batch(5, 6, "zstd"), 10),
                (RESET, ".config.json", 1),
            ]),
            (OLDER, None): listing(objects=[(OLDER, batch(2, 3), 5)]),
            (EMPTY, None): listing(),
        }

        def opener(url):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            prefix = query["prefix"][0]
            reset = prefix[len(archive.PREFIX):].rstrip("/") or None
            self.assertEqual(query["max-keys"], ["2"])
            self.assertEqual("delimiter" in query, reset is None)
            return pages.pop((reset, query.get("continuation-token", [None])[0]))

        report = archive.inventory(limit=2, opener=opener)
        self.assertFalse(pages)
        self.assertEqual(list(report["resets"]), [EMPTY, OLDER, RESET])
        current = report["resets"][RESET]
        self.assertEqual(current["batch_count"], 3)
        self.assertEqual(current["size_bytes"], 60)
        self.assertEqual([row["first"] for row in current["batches"]], [4, 5, 8])
        self.assertEqual(current["ranges"], [[4, 6], [8, 10]])
        self.assertEqual(current["internal_gaps"], [[7, 7]])
        self.assertEqual(current["leading_gap"], [2, 3])
        self.assertEqual(current["recorded_ledger_count"], 6)
        self.assertEqual(current["first_available_ledger"], 4)
        self.assertEqual(current["last_available_ledger"], 10)
        self.assertEqual(current["expected_ledgers_through_last_available"], 9)
        self.assertAlmostEqual(current["coverage_fraction_through_last_available"], 6 / 9)
        self.assertEqual(report["resets"][OLDER]["coverage_fraction_through_last_available"], 1)
        empty = report["resets"][EMPTY]
        self.assertEqual(empty["batch_count"], 0)
        self.assertEqual(empty["recorded_ledger_count"], 0)
        self.assertIsNone(empty["last_available_ledger"])
        self.assertIsNone(empty["coverage_fraction_through_last_available"])

    def test_single_reset_and_empty_intermediate_page(self):
        pages = iter([listing(token="next"), listing(objects=[(RESET, batch(2, 2), 9)])])
        report = archive.inventory(RESET, opener=lambda url: next(pages))
        self.assertEqual(list(report["resets"]), [RESET])
        self.assertEqual(report["resets"][RESET]["ranges"], [[2, 2]])

    def test_repeated_token_cycle_and_duplicate_keys_fail(self):
        scenarios = [
            [listing(token="a"), listing(token="b"), listing(token="a")],
            [listing(objects=[(RESET, batch(2, 3), 1)], token="a"),
             listing(objects=[(RESET, batch(2, 3), 1)])],
        ]
        for pages in scenarios:
            with self.subTest(pages=pages), self.assertRaisesRegex(ValueError, "repeated|duplicate"):
                responses = iter(pages)
                archive.inventory(RESET, opener=lambda url: next(responses))

    def test_duplicate_reset_prefix_across_pages_fails(self):
        pages = iter([listing(resets=[RESET], token="a"), listing(resets=[RESET])])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            archive.inventory(opener=lambda url: next(pages))

    def test_later_page_failure_propagates(self):
        pages = iter([listing(token="a"), io.BytesIO(b"not XML")])
        with self.assertRaises(archive.ET.ParseError):
            archive.inventory(RESET, opener=lambda url: next(pages))

    def test_cli_inventory_dispatch(self):
        output = io.StringIO()
        with patch.object(sys, "argv", ["testnet_archive.py", "inventory", RESET, "--limit", "7"]), \
                patch.object(archive, "inventory", return_value={"resets": {}}) as scan, \
                redirect_stdout(output):
            self.assertEqual(archive.main(), 0)
        scan.assert_called_once_with(RESET, limit=7, attempts=3)
        self.assertEqual(json.loads(output.getvalue()), {"resets": {}})
