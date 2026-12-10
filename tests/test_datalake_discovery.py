"""Backend discovery imports and report consistency without network access."""

import importlib.util
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))

import datalake_discovery as service
import testnet_archive as archive

RESET = "2025-06-18"
OTHER = "2025-08-14"
KEY = "FFFFFFFD--2-3.xdr.zst"
LATER = "FFFFFFFA--5.xdr.zst"


def page(*, resets=(), batches=(), token=None):
    rows = [f"<CommonPrefixes><Prefix>{service.PREFIX}{date}/</Prefix></CommonPrefixes>"
            for date in resets]
    rows += [f"<Contents><Key>{service.PREFIX}{date}/{key}</Key><Size>{size}</Size></Contents>"
             for date, key, size in batches]
    pagination = (f"<IsTruncated>true</IsTruncated><NextContinuationToken>{token}</NextContinuationToken>"
                  if token else "<IsTruncated>false</IsTruncated>")
    return io.BytesIO(('<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                       + pagination + "".join(rows) + "</ListBucketResult>").encode())


class DiscoveryServiceTest(unittest.TestCase):
    def test_cli_exports_share_service_implementation(self):
        for name in ("object_key", "request", "retry", "coverage", "list_page",
                     "all_entries", "list_resets", "inventory"):
            self.assertIs(getattr(archive, name), getattr(service, name))

    def test_backend_service_reports_without_cli_or_payload_download(self):
        def opener():
            pages = iter([page(resets=[RESET, OTHER]),
                          page(batches=[(RESET, KEY, 10)], token="next"),
                          page(batches=[(RESET, LATER, 20)]),
                          page(batches=[(OTHER, KEY, 40)])])
            return lambda url: next(pages)

        with patch("builtins.print", side_effect=AssertionError("service printed output")):
            inventory = service.inventory(opener=opener())
            incremental = service.discover(opener=opener())
            def reader(reset, token, limit, *, attempts):
                return service.list_page(reset, token, limit, attempts=attempts,
                                         opener=gap_open)
            gap_open = opener()
            gaps = service.discover_gaps(page_loader=reader)
            gap_open = opener()
            estimate = service.estimate(reader)
        self.assertEqual(inventory["resets"][RESET]["ranges"], [[2, 3], [5, 5]])
        self.assertEqual(gaps["resets"][RESET]["missing_ranges"], [[4, 4]])
        self.assertTrue(gaps["resets"][RESET]["tail_unknown"])
        self.assertEqual(estimate["total_compressed_bytes"], 70)
        self.assertEqual(estimate["total_objects"], 3)
        self.assertEqual(len(incremental["new_batches"]), 3)
        self.assertEqual(incremental["snapshot"]["resets"][OTHER],
                         inventory["resets"][OTHER]["batches"])

    def test_shared_pagination_rejects_duplicate_and_invalid_tokens(self):
        for pages in (
            [{"entries": [{"key": KEY}], "next_token": "more"},
             {"entries": [{"key": KEY}], "next_token": None}],
            [{"entries": [], "next_token": "more"},
             {"entries": [], "next_token": "more"}],
            [{"entries": [], "next_token": ""}],
        ):
            responses = iter(pages)
            with self.assertRaises(ValueError):
                list(service.iter_entries(RESET, page_loader=lambda *a, **kw: next(responses)))

    def test_reports_fail_on_later_page_error(self):
        for failing_reset in (None, RESET):
            def reader(reset, token, limit, *, attempts):
                if token:
                    raise OSError("second page failed")
                entries = ([{"reset_date": RESET}] if reset is None else
                           [{"key": KEY, "first": 2, "last": 3, "size_bytes": 10}])
                return {"entries": entries,
                        "next_token": "more" if reset == failing_reset else None}

            for operation in (lambda: service.discover_gaps(page_loader=reader),
                              lambda: service.estimate(reader)):
                with self.subTest(failing_reset=failing_reset):
                    with self.assertRaisesRegex(OSError, "second page failed"):
                        operation()

    def test_importing_service_does_not_import_collector_or_run_cli(self):
        import subprocess
        result = subprocess.run(
            [sys.executable, "-c", "import sys; import tools; import datalake_discovery; "
             "assert 'testnet_archive' not in sys.modules"],
            cwd=TOOLS.parent, capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")
