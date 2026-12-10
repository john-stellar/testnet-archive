"""Test public source coverage publication without downloading any objects."""
import datetime as dt
import runpy
import unittest
from pathlib import Path

from tests.test_inventory import RESET, OLDER, batch, listing

build_source_coverage = runpy.run_path(
    str(Path(__file__).resolve().parents[2] / "tools" / "publish/publish-source-coverage.py")
)["build_source_coverage"]


class PublishSourceCoverageTest(unittest.TestCase):
    def test_complete_source_snapshot_includes_empty_reset(self):
        pages = iter([
            listing(resets=[RESET, OLDER]),
            listing(),
            listing(objects=[(RESET, batch(4, 6), 10)], token="next"),
            listing(objects=[(RESET, batch(6, 8), 20)]),
        ])
        report = build_source_coverage(opener=lambda url: next(pages))
        self.assertEqual(report["schema"], "stellar-testnet-source-coverage-v1")
        self.assertEqual(dt.datetime.fromisoformat(report["observed_at_utc"]).utcoffset(),
                         dt.timedelta(0))
        self.assertEqual(report["resets"], [
            {"reset_date": OLDER, "ranges": []},
            {"reset_date": RESET, "ranges": [[4, 8]]},
        ])

    def test_failed_page_does_not_publish_partial_snapshot(self):
        pages = iter([listing(resets=[RESET]), listing(token="next")])
        def opener(url):
            try:
                return next(pages)
            except StopIteration:
                raise ValueError("listing failed")
        with self.assertRaisesRegex(ValueError, "listing failed"):
            build_source_coverage(opener=opener)
