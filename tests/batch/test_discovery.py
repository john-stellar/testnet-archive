"""Regression tests for reset-aware incremental discovery."""
import datetime as dt
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import patch

from tests.test_inventory import RESET, OLDER, EMPTY, batch, listing

spec = importlib.util.spec_from_file_location(
    "discover_batches", Path(__file__).resolve().parents[2] / "tools" / "discover-batches.py"
)
discovery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(discovery)


def scan(*pages, previous=None, day=1):
    responses = iter(pages)
    result = discovery.discover(previous, opener=lambda url: next(responses), limit=2,
                                clock=lambda: dt.datetime(2026, 9, day, tzinfo=dt.timezone.utc))
    if next(responses, None) is not None:
        raise AssertionError("unconsumed listing page")
    return result


class DiscoveryTest(unittest.TestCase):
    def test_incremental_reset_late_arrival_size_change_and_disappearance(self):
        a, b, c = batch(2, 3), batch(4, 5), batch(6, 7)
        first = scan(
            listing(resets=[OLDER]),
            listing(objects=[(OLDER, a, 10), (OLDER, c, 30)], token="older"),
            listing(objects=[(OLDER, b, 20)]),
        )
        self.assertTrue(first["initial_scan"])
        self.assertEqual(len(first["new_batches"]), 3)
        later = scan(
            listing(resets=[RESET], token="reset"),
            listing(resets=[OLDER]),
            listing(objects=[(OLDER, a, 11), (OLDER, c, 30)], token="more"),
            listing(objects=[(OLDER, batch(8, 9), 40)]),
            listing(objects=[(RESET, a, 10)]),
            previous=first["snapshot"],
        )
        self.assertFalse(later["initial_scan"])
        self.assertEqual([(row["reset_date"], row["key"]) for row in later["new_batches"]],
                         [(OLDER, batch(8, 9)), (RESET, a)])
        self.assertEqual([row["key"] for row in later["missing_batches"]], [b])
        self.assertEqual(later["changed_batches"][0]["previous"]["size_bytes"], 10)
        self.assertEqual(later["changed_batches"][0]["current"]["size_bytes"], 11)
        self.assertEqual(later["changed_batches"][0]["changed_fields"], ["size_bytes"])

    def test_coverage_changes_compare_reset_qualified_ledger_ranges(self):
        first = scan(
            listing(resets=[OLDER]),
            listing(objects=[(OLDER, batch(2, 5), 10)]),
        )
        later = scan(
            listing(resets=[RESET, OLDER]),
            listing(objects=[(OLDER, batch(2, 3), 10)], token="older"),
            listing(objects=[(OLDER, batch(7, 8), 20)]),
            listing(objects=[(RESET, batch(4, 4), 5)]),
            previous=first["snapshot"],
        )
        changes = later["coverage_changes"]
        self.assertTrue(changes["baseline_available"])
        self.assertEqual(changes["new_resets"], [RESET])
        self.assertEqual(changes["missing_resets"], [])
        by_reset = {row["reset_date"]: row for row in changes["resets"]}
        self.assertEqual(by_reset[OLDER]["added_ranges"], [[7, 8]])
        self.assertEqual(by_reset[OLDER]["removed_ranges"], [[4, 5]])
        self.assertEqual(by_reset[RESET]["added_ranges"], [[4, 4]])
        self.assertEqual(by_reset[RESET]["removed_ranges"], [])
        self.assertEqual(changes["added_ledger_count"], 3)
        self.assertEqual(changes["removed_ledger_count"], 2)

    def test_initial_scan_does_not_report_every_existing_ledger_as_a_change(self):
        report = scan(
            listing(resets=[RESET]),
            listing(objects=[(RESET, batch(2, 4), 10)]),
        )
        self.assertTrue(report["initial_scan"])
        self.assertEqual(report["coverage_changes"], {
            "baseline_available": False,
            "new_resets": [],
            "missing_resets": [],
            "resets": [],
            "added_ledger_count": 0,
            "removed_ledger_count": 0,
        })

    def test_observation_history_survives_absence_reappearance_and_reset(self):
        key = batch(2, 3)
        first = scan(listing(resets=[OLDER]), listing(objects=[(OLDER, key, 10)]))
        second = scan(listing(resets=[RESET, OLDER]), listing(),
                      listing(objects=[(RESET, key, 20)]), previous=first["snapshot"], day=2)
        third = scan(listing(resets=[OLDER]), listing(objects=[(OLDER, key, 11)]),
                     previous=second["snapshot"], day=3)
        history = third["snapshot"]["observations"]
        stamp = lambda day: f"2026-09-0{day}T00:00:00+00:00"
        self.assertEqual(history[OLDER][key], {
            "first_observed_at_utc": stamp(1), "last_observed_at_utc": stamp(3)})
        self.assertEqual(history[RESET][key], {
            "first_observed_at_utc": stamp(2), "last_observed_at_utc": stamp(2)})
        self.assertEqual(second["snapshot"]["observations"][OLDER][key]["last_observed_at_utc"],
                         stamp(1))
        self.assertEqual([row["reset_date"] for row in third["new_batches"]], [OLDER])
        self.assertEqual(third["snapshot"]["observed_at_utc"], stamp(3))
        fourth = scan(listing(resets=[OLDER]), listing(objects=[(OLDER, key, 12)]),
                      previous=third["snapshot"], day=4)
        self.assertEqual(fourth["changed_batches"][0]["current"]["size_bytes"], 12)
        self.assertEqual(fourth["snapshot"]["observations"][OLDER][key], {
            "first_observed_at_utc": stamp(1), "last_observed_at_utc": stamp(4)})

    def test_legacy_baseline_does_not_invent_observation_times(self):
        key = batch(2, 3)
        baseline = {"schema_version": 1, "source": discovery.SOURCE,
                    "resets": {OLDER: [{"key": key, "first": 2, "last": 3, "size_bytes": 10}]}}
        report = scan(listing(resets=[OLDER]), listing(), previous=baseline)
        self.assertEqual(report["snapshot"]["observations"][OLDER][key], {
            "first_observed_at_utc": None, "last_observed_at_utc": None})
        later = scan(listing(resets=[OLDER]), listing(objects=[(OLDER, key, 10)]),
                     previous=report["snapshot"], day=2)
        stamp = "2026-09-02T00:00:00+00:00"
        self.assertEqual(later["snapshot"]["observations"][OLDER][key], {
            "first_observed_at_utc": stamp, "last_observed_at_utc": stamp})

    def test_invalid_history_and_regressing_clock(self):
        key = batch(2, 3)
        snapshot = scan(listing(resets=[OLDER]), listing(objects=[(OLDER, key, 10)]),
                        day=2)["snapshot"]
        with self.assertRaisesRegex(ValueError, "precedes"):
            scan(listing(resets=[OLDER]), listing(), previous=snapshot, day=1)
        for invalid in (None, "2026-09-01T00:00:00+00:00", "2026-09-03T00:00:00+00:00",
                        "2026-09-02T00:00:00", "2026-09-02T00:00:00+01:00"):
            with self.subTest(invalid=invalid):
                corrupt = json.loads(json.dumps(snapshot))
                corrupt["observations"][OLDER][key]["last_observed_at_utc"] = invalid
                with patch.object(discovery.archive, "inventory") as inventory:
                    with self.assertRaises(ValueError):
                        discovery.discover(corrupt)
                    inventory.assert_not_called()
        corrupt = json.loads(json.dumps(snapshot))
        corrupt["observations"] = {}
        with self.assertRaisesRegex(ValueError, "missing observation"):
            discovery.discover(corrupt)

    def test_same_size_metadata_changes_and_reset_isolation(self):
        key = batch(2, 3)

        def page(reset, etag, modified, storage):
            xml = listing(objects=[(reset, key, 10)]).getvalue()
            metadata = (f'<ETag>"{etag}"</ETag><LastModified>{modified}</LastModified>'
                        f'<StorageClass>{storage}</StorageClass>').encode()
            return io.BytesIO(xml.replace(b"</Contents>", metadata + b"</Contents>"))

        first = scan(listing(resets=[OLDER, RESET]),
                     page(OLDER, "abc-2", "2026-08-01T00:00:00.000Z", "STANDARD"),
                     page(RESET, "abc-2", "2026-08-01T00:00:00.000Z", "STANDARD"))
        self.assertEqual(first["snapshot"]["resets"][OLDER][0]["etag"], '"abc-2"')
        second = scan(listing(resets=[OLDER, RESET]),
                      page(OLDER, "def-2", "2026-08-02T00:00:00.000Z", "STANDARD_IA"),
                      page(RESET, "abc-2", "2026-08-01T00:00:00.000Z", "STANDARD"),
                      previous=first["snapshot"])
        self.assertEqual(len(second["changed_batches"]), 1)
        change = second["changed_batches"][0]
        self.assertEqual(change["current"]["reset_date"], OLDER)
        self.assertEqual(change["changed_fields"], ["etag", "last_modified", "storage_class"])
        self.assertEqual(change["current"]["size_bytes"], change["previous"]["size_bytes"])
        self.assertEqual(change["previous"]["etag"], '"abc-2"')
        self.assertEqual(change["current"]["etag"], '"def-2"')
        self.assertEqual(second["new_batches"], [])
        self.assertEqual(second["missing_batches"], [])

    def test_legacy_snapshot_and_missing_metadata_are_not_changes(self):
        key = batch(2, 3)
        legacy = {"snapshot": {"schema_version": 1, "source": discovery.SOURCE,
                               "resets": {RESET: [{"key": key, "first": 2, "last": 3,
                                                  "size_bytes": 10}]}}}
        def observed(size):
            xml = listing(objects=[(RESET, key, size)]).getvalue()
            return io.BytesIO(xml.replace(b"</Contents>", b'<ETag>"abc"</ETag></Contents>'))

        enriched = scan(listing(resets=[RESET]), observed(10), previous=legacy["snapshot"])
        self.assertEqual(enriched["changed_batches"], [])
        self.assertEqual(enriched["snapshot"]["resets"][RESET][0]["etag"], '"abc"')
        changed = scan(listing(resets=[RESET]), observed(11), previous=legacy["snapshot"])
        self.assertEqual(changed["changed_batches"][0]["changed_fields"], ["size_bytes"])
        missing = scan(listing(resets=[RESET]), listing(objects=[(RESET, key, 10)]),
                       previous=enriched["snapshot"])
        self.assertEqual(missing["changed_batches"], [])

    def test_malformed_metadata_rejected_in_listing_and_baseline(self):
        key = batch(2, 3)
        xml = listing(objects=[(RESET, key, 10)]).getvalue()
        for metadata in (b"<ETag/>", b"<ETag>a</ETag><ETag>b</ETag>"):
            with self.subTest(metadata=metadata), self.assertRaisesRegex(ValueError, "metadata"):
                scan(listing(resets=[RESET]),
                     io.BytesIO(xml.replace(b"</Contents>", metadata + b"</Contents>")))
        baseline = scan(listing(resets=[RESET]), listing(objects=[(RESET, key, 10)]))
        baseline["snapshot"]["resets"][RESET][0]["etag"] = 123
        with patch.object(discovery.archive, "inventory") as inventory:
            with self.assertRaisesRegex(ValueError, "metadata"):
                discovery.discover(baseline["snapshot"])
            inventory.assert_not_called()

    def test_empty_and_unchanged_scans(self):
        first = scan(listing(resets=[EMPTY]), listing())
        self.assertEqual(first["snapshot"]["resets"], {EMPTY: []})
        second = scan(listing(resets=[EMPTY]), listing(), previous=first["snapshot"])
        for field in ("new_batches", "changed_batches", "missing_batches"):
            self.assertEqual(second[field], [])

    def test_later_page_failure_and_duplicate_fail(self):
        for page in (io.BytesIO(b"invalid XML"),
                     listing(objects=[(RESET, batch(2, 3), 1)])):
            with self.subTest(page=page), self.assertRaises(
                    (ValueError, discovery.ET.ParseError)):
                scan(listing(resets=[RESET]),
                     listing(objects=[(RESET, batch(2, 3), 1)], token="next"), page)

    def test_invalid_baseline_rejected_before_network(self):
        baseline = {"schema_version": 1, "source": discovery.SOURCE,
                    "resets": {RESET: [{"key": batch(2, 3), "first": 2,
                                       "last": 4, "size_bytes": 10}]}}
        with patch.object(discovery.archive, "inventory") as inventory:
            with self.assertRaises(ValueError):
                discovery.discover(baseline)
            inventory.assert_not_called()

    def test_cli_round_trip_and_no_partial_report(self):
        first = scan(listing(resets=[RESET]), listing())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "previous.json"
            path.write_text(json.dumps(first), encoding="utf-8")
            with patch.object(sys, "argv", ["discover-batches.py", "--previous", str(path)]):
                output = io.StringIO()
                with patch.object(discovery.archive, "inventory",
                                  return_value={"resets": {RESET: {"batches": []}}}), redirect_stdout(output):
                    self.assertEqual(discovery.main(), 0)
                self.assertFalse(json.loads(output.getvalue())["initial_scan"])
                output = io.StringIO()
                with patch.object(discovery.archive, "inventory", side_effect=OSError("network")), \
                        redirect_stdout(output), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    discovery.main()
                self.assertEqual(output.getvalue(), "")
                self.assertEqual(json.loads(path.read_text(encoding="utf-8")), first)


if __name__ == "__main__":
    unittest.main()
