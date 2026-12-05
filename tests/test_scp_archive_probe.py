import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from scp_archive_probe import ROOTS, checkpoint_path, inspect


class SCPArchiveProbeTests(unittest.TestCase):
    def test_checkpoint_paths(self):
        self.assertEqual(checkpoint_path("scp", 63), "scp/00/00/00/scp-0000003f.xdr.gz")
        self.assertEqual(checkpoint_path("ledger", 0x1234567f),
                         "ledger/12/34/56/ledger-1234567f.xdr.gz")
        for bad in (0, 64, True, -1, 0x10000003f):
            with self.assertRaises(ValueError):
                checkpoint_path("scp", bad)

    def test_missing_scp_is_an_observation_not_a_proof(self):
        def fetch(url, metadata=False):
            if metadata:
                return {"http_status": 200, "current_ledger": 127}
            return {"http_status": 404 if "/scp/" in url else 206}

        report = inspect(ROOTS[0], fetch)
        self.assertEqual([x["checkpoint"] for x in report["observations"]],
                         [63, 63, 127, 127])
        self.assertEqual([x["http_status"] for x in report["observations"]],
                         [206, 404, 206, 404])

    def test_unavailable_or_invalid_state_does_not_invent_latest(self):
        for state in ({"error": "timeout"}, {"current_ledger": "127"},
                      {"current_ledger": 128}, {"current_ledger": True}):
            report = inspect(ROOTS[1], lambda url, metadata=False:
                             state if metadata else {"http_status": 403})
            self.assertEqual(report["state"], state)
            self.assertEqual([x["checkpoint"] for x in report["observations"]], [63, 63])
